"""Create and target tenant-scoped negotiations from verified opportunities."""

import dataclasses
from decimal import Decimal, InvalidOperation
from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.errors import Conflict, NotFound, ValidationFailed
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.opportunity import Opportunity, OpportunityConfidence, OpportunityStatus
from app.models.price_observation import PriceObservation
from app.models.quote import QuoteLine
from app.models.savings import SavingsEvent
from app.models.supplier import Supplier
from app.rules import policy as policy_rules
from app.rules.reassess import Recommendation, currency_minor_unit, reassess
from app.services.audit import audit, snapshot
from app.services.negotiation_fsm import Event, transition
from app.services.policy import get_or_create_policy


def _supplier_facts(supplier: Supplier) -> policy_rules.SupplierFacts:
    return policy_rules.SupplierFacts(
        score=int(supplier.score) if supplier.score is not None else None,
        strategic=False,
        spend_12m={},
    )


def _json_safe(value: object) -> object:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _violations(result: policy_rules.PolicyResult) -> list[dict[str, object]]:
    return cast(
        "list[dict[str, object]]",
        _json_safe([dataclasses.asdict(violation) for violation in result.violations]),
    )


def _raise_policy_conflict(result: policy_rules.PolicyResult) -> None:
    first = result.violations[0]
    raise Conflict(
        first.detail,
        type=first.code,
        title="Negotiation policy violation",
        extensions={"violations": _violations(result)},
    )


async def _source_prices(
    session: AsyncSession, opportunity: Opportunity
) -> tuple[Decimal, Decimal]:
    """Read the persisted normalized source values that become snapshots."""

    if opportunity.baseline_observation_id is None:
        raise Conflict(
            "Opportunity has no baseline observation",
            type="opportunity_not_negotiable",
            title="Opportunity cannot be negotiated",
        )
    baseline = await session.get(PriceObservation, opportunity.baseline_observation_id)
    if baseline is None or baseline.normalized_unit_price is None:
        raise Conflict(
            "Opportunity baseline price is unresolved",
            type="opportunity_not_negotiable",
            title="Opportunity cannot be negotiated",
        )

    alternative: PriceObservation | QuoteLine | None
    if opportunity.alternative_type == "quote_line":
        alternative = await session.get(QuoteLine, opportunity.alternative_id)
    elif opportunity.alternative_type == "price_observation":
        alternative = await session.get(PriceObservation, opportunity.alternative_id)
    else:
        alternative = None
    if alternative is None or alternative.normalized_unit_price is None:
        raise Conflict(
            "Opportunity alternative price is unresolved",
            type="opportunity_not_negotiable",
            title="Opportunity cannot be negotiated",
        )

    return baseline.normalized_unit_price, alternative.normalized_unit_price


async def create_from_opportunity(
    session: AsyncSession, opportunity: Opportunity, actor: Principal
) -> Negotiation:
    """Start an INITIATED negotiation from one open, verified opportunity."""

    locked = await session.scalar(
        select(Opportunity)
        .where(Opportunity.id == opportunity.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise NotFound(f"Opportunity {opportunity.id} was not found")
    if locked.status != OpportunityStatus.OPEN.value:
        raise Conflict(
            "Opportunity must be open to start a negotiation",
            type="opportunity_not_open",
            title="Opportunity is not open",
        )
    if locked.confidence != OpportunityConfidence.VERIFIED.value:
        raise Conflict(
            "resolve the assumption in review first",
            type="opportunity_not_verified",
            title="Opportunity is not verified",
        )
    if locked.canonical_item_id is None:
        raise Conflict(
            "Opportunity has no canonical item",
            type="opportunity_not_negotiable",
            title="Opportunity cannot be negotiated",
        )

    supplier = await session.get(Supplier, locked.supplier_id)
    if supplier is None:
        raise NotFound(f"Supplier {locked.supplier_id} was not found")
    policy = await get_or_create_policy(session, locked.tenant_id)
    result = policy_rules.evaluate(
        policy_rules.ProposedSend(risk_tier=""),
        policy,
        _supplier_facts(supplier),
        policy_rules.PolicyContext(),
    )
    if not result.ok:
        _raise_policy_conflict(result)

    baseline_price, reference_price = await _source_prices(session, locked)
    before_opportunity = snapshot(locked)
    negotiation = Negotiation.new(
        tenant_id=locked.tenant_id,
        supplier_id=locked.supplier_id,
        canonical_item_id=locked.canonical_item_id,
        opportunity_id=locked.id,
        owner_user_id=actor.user_id,
        currency=locked.currency,
        reference_price=reference_price,
        baseline_price=baseline_price,
    )
    session.add(negotiation)
    locked.status = OpportunityStatus.NEGOTIATING.value
    await session.flush()
    await session.refresh(locked)

    savings_events = (
        await session.scalars(
            select(SavingsEvent).where(
                SavingsEvent.tenant_id == locked.tenant_id,
                SavingsEvent.opportunity_id == locked.id,
            )
        )
    ).all()
    for savings_event in savings_events:
        savings_event.negotiation_id = negotiation.id

    await session.flush()
    await session.refresh(negotiation)
    await audit(
        session,
        action="negotiation.create",
        entity_type="negotiation",
        entity_id=negotiation.id,
        before=None,
        after=cast("dict[str, object]", snapshot(negotiation)),
        actor=actor,
    )
    await audit(
        session,
        action="opportunity.negotiate",
        entity_type="opportunity",
        entity_id=locked.id,
        before=cast("dict[str, object]", before_opportunity),
        after=cast("dict[str, object]", snapshot(locked)),
        actor=actor,
    )
    return negotiation


async def set_target(
    session: AsyncSession,
    negotiation: Negotiation,
    target: Decimal,
    walk_away: Decimal,
    actor: Principal,
) -> Negotiation:
    """Validate the target ordering and policy, persist it, then transition."""

    locked = await session.scalar(
        select(Negotiation)
        .where(Negotiation.id == negotiation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise NotFound(f"Negotiation {negotiation.id} was not found")
    reference = locked.reference_price
    if reference is None or not (target <= walk_away <= reference):
        raise ValidationFailed(
            "target_price must be less than or equal to walk_away_price, which must be "
            "less than or equal to reference_price",
            type="target_price_order_invalid",
            title="Target price order is invalid",
        )

    supplier = await session.get(Supplier, locked.supplier_id)
    if supplier is None:
        raise NotFound(f"Supplier {locked.supplier_id} was not found")
    policy = await get_or_create_policy(session, locked.tenant_id)
    result = policy_rules.evaluate(
        policy_rules.ProposedAsk(
            target_price=target,
            reference_price=reference,
            payment_terms_days=0,
        ),
        policy,
        _supplier_facts(supplier),
        policy_rules.PolicyContext(walk_away_price=walk_away),
    )
    if not result.ok:
        _raise_policy_conflict(result)

    locked.target_price = target
    locked.walk_away_price = walk_away
    await session.flush()
    return await transition(session, locked, Event.SET_TARGET, actor)


async def _latest_counter_message(
    session: AsyncSession, negotiation: Negotiation
) -> NegotiationMessage:
    """Return the latest checked inbound counter for a COUNTER negotiation."""

    message = await session.scalar(
        select(NegotiationMessage)
        .where(
            NegotiationMessage.negotiation_id == negotiation.id,
            NegotiationMessage.direction == "in",
        )
        .order_by(NegotiationMessage.created_at.desc(), NegotiationMessage.id.desc())
        .limit(1)
    )
    if message is None or (message.classification or {}).get("kind") != "counter":
        raise Conflict(
            "Negotiation has no supplier counter message",
            type="counter_message_missing",
            title="Counter message is required",
        )
    return message


def _counter_price(message: NegotiationMessage) -> Decimal:
    """Parse the normalized counter price stored by reply classification."""

    raw = (message.classification or {}).get("counter_price")
    if not isinstance(raw, str):
        raise Conflict(
            "Counter message has no usable price",
            type="counter_price_missing",
            title="Counter price is required",
        )
    try:
        price = Decimal(raw)
    except InvalidOperation as exc:
        raise Conflict(
            "Counter message has no usable price",
            type="counter_price_missing",
            title="Counter price is required",
        ) from exc
    if not price.is_finite() or price <= 0:
        raise Conflict(
            "Counter message has no usable price",
            type="counter_price_missing",
            title="Counter price is required",
        )
    return price


async def reassess_counter(
    session: AsyncSession,
    negotiation: Negotiation,
    actor: Principal,
) -> tuple[Negotiation, Recommendation]:
    """Recommend the next buyer action and apply only a new ask round."""

    locked = await session.scalar(
        select(Negotiation)
        .where(Negotiation.id == negotiation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise NotFound(f"Negotiation {negotiation.id} was not found")

    message = await _latest_counter_message(session, locked)
    counter = _counter_price(message)
    if locked.target_price is None or locked.walk_away_price is None:
        raise Conflict(
            "Negotiation has no target and walk-away prices",
            type="negotiation_targets_missing",
            title="Negotiation targets are required",
        )
    if locked.reference_price is None:
        raise Conflict(
            "Negotiation has no reference price",
            type="negotiation_reference_missing",
            title="Negotiation reference is required",
        )

    supplier = await session.get(Supplier, locked.supplier_id)
    if supplier is None:
        raise NotFound(f"Supplier {locked.supplier_id} was not found")
    policy = await get_or_create_policy(session, locked.tenant_id)
    raw_terms = (message.classification or {}).get("terms_days")
    payment_terms_days = int(raw_terms) if isinstance(raw_terms, (int, str)) else 0
    recommendation = reassess(
        counter,
        locked.target_price,
        locked.walk_away_price,
        locked.reference_price,
        policy,
        locked.round,
        supplier=_supplier_facts(supplier),
        payment_terms_days=payment_terms_days,
        minor_unit=currency_minor_unit(locked.currency),
    )

    # Recommendations to accept or escalate are buyer decisions. Only an
    # ask-again recommendation creates a new target and starts the next round.
    if recommendation.action == "ask_again" and recommendation.proposed_target is not None:
        locked.target_price = recommendation.proposed_target
        await session.flush()
        locked = await transition(
            session,
            locked,
            Event.REASSESS,
            actor,
            message=message,
            recommendation=recommendation,
        )
    return locked, recommendation


async def accept_counter(
    session: AsyncSession,
    negotiation: Negotiation,
    actor: Principal,
) -> tuple[Negotiation, NegotiationMessage]:
    """Record buyer acceptance of the latest counter as written evidence."""

    locked = await session.scalar(
        select(Negotiation)
        .where(Negotiation.id == negotiation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise NotFound(f"Negotiation {negotiation.id} was not found")

    message = await _latest_counter_message(session, locked)
    locked.target_price = _counter_price(message)
    classification = dict(message.classification or {})
    classification["written_confirmation"] = True
    classification["written_confirmation_reference"] = str(message.id)
    message.classification = classification
    await session.flush()
    updated = await transition(session, locked, Event.ACCEPT_COUNTER, actor, message=message)
    return updated, message


__all__ = [
    "accept_counter",
    "create_from_opportunity",
    "reassess_counter",
    "set_target",
]
