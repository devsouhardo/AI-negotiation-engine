"""Create and target tenant-scoped negotiations from verified opportunities."""

import dataclasses
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal, cast
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import draft_ask as draft_ask_ai
from app.ai.provider import Provider
from app.auth.principal import Principal
from app.db.base import uuid7
from app.errors import Conflict, NotFound, ValidationFailed
from app.jobs.queue import enqueue
from app.models.approval import Approval, ApprovalStatus
from app.models.document import Document
from app.models.evidence import EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.opportunity import Opportunity, OpportunityConfidence, OpportunityStatus
from app.models.price_observation import PriceObservation
from app.models.quote import QuoteLine
from app.models.savings import SavingsEvent
from app.models.supplier import Supplier
from app.rules import policy as policy_rules
from app.rules.claim_verify import FirewallContext
from app.rules.draft_checks import claims_reference_allowed_evidence, numbers_outside_claims
from app.rules.reassess import Recommendation, currency_minor_unit, pct_from_target, reassess
from app.rules.savings import agreed as agreed_savings_of
from app.rules.types import NormalizedPrice
from app.services import approvals as approvals_service
from app.services import autonomy, draft_claims, firewall
from app.services import evidence as evidence_service
from app.services import savings as savings_service
from app.services.audit import audit, snapshot
from app.services.denials import record_denial
from app.services.negotiation_fsm import TRANSITIONS, Event, transition
from app.services.policy import get_or_create_policy
from app.services.settings import get_or_create_settings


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


async def _refuse_by_policy(  # noqa: PLR0913
    session: AsyncSession,
    actor: Principal,
    *,
    tenant_id: UUID,
    entity_type: str,
    entity_id: UUID,
    result: policy_rules.PolicyResult,
    proposed: dict[str, object],
) -> None:
    first = result.violations[0]
    await record_denial(
        session,
        action="negotiation.policy_refused",
        tenant_id=tenant_id,
        actor=actor,
        entity_type=entity_type,
        entity_id=entity_id,
        details={
            "problem_type": first.code,
            "violations": _violations(result),
            **proposed,
        },
    )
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
        await _refuse_by_policy(
            session,
            actor,
            tenant_id=locked.tenant_id,
            entity_type="opportunity",
            entity_id=locked.id,
            result=result,
            proposed={"supplier_id": locked.supplier_id},
        )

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


async def _locked(session: AsyncSession, negotiation: Negotiation) -> Negotiation:
    """Re-read ``negotiation`` under ``SELECT ... FOR UPDATE`` for this transaction."""

    locked = await session.scalar(
        select(Negotiation)
        .where(Negotiation.id == negotiation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise NotFound(f"Negotiation {negotiation.id} was not found")
    return locked


def _require_transition(negotiation: Negotiation, event: Event) -> None:
    """409 before any write when ``event`` cannot leave the negotiation's state."""

    state = NegotiationState(negotiation.state)
    if (state, event) not in TRANSITIONS:
        raise Conflict(f"{state} + {event}", type="illegal_transition")


async def set_target(
    session: AsyncSession,
    negotiation: Negotiation,
    target: Decimal,
    walk_away: Decimal,
    actor: Principal,
) -> Negotiation:
    """Validate the target ordering and policy, persist it, then transition."""

    locked = await _locked(session, negotiation)
    await _apply_target(session, locked, target, walk_away, actor)
    return await transition(session, locked, Event.SET_TARGET, actor)


async def edit_target(
    session: AsyncSession,
    negotiation: Negotiation,
    target: Decimal,
    walk_away: Decimal,
    actor: Principal,
) -> Negotiation:
    """Reopen the target step from an ask still waiting on its approval (#799).

    The pending approval is withdrawn, not decided, and the round, its draft and
    the approval stay on the record; the buyer drafts the next ask from the new
    target. A decided ask is past editing: send it, or close the negotiation.
    """

    locked = await _locked(session, negotiation)
    _require_transition(locked, Event.EDIT_TARGET)
    outbound = [
        message
        for message in locked.messages
        if message.direction == "out" and message.round == locked.round
    ]
    approval = None if not outbound else await approvals_service.latest_for(session, outbound[-1])
    if approval is None or approval.status != ApprovalStatus.PENDING.value:
        raise Conflict(
            "The ask's approval is already decided; send it or close the negotiation",
            type="approval_not_pending",
            title="Approval is not pending",
        )
    await _apply_target(session, locked, target, walk_away, actor)
    updated = await transition(
        session, locked, Event.EDIT_TARGET, actor, message=outbound[-1], approval_id=approval.id
    )
    await approvals_service.withdraw(session, approval, actor)
    return updated


async def _apply_target(
    session: AsyncSession,
    locked: Negotiation,
    target: Decimal,
    walk_away: Decimal,
    actor: Principal,
) -> None:
    """Check a target against its ordering and the tenant's policy, then store it."""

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
        await _refuse_by_policy(
            session,
            actor,
            tenant_id=locked.tenant_id,
            entity_type="negotiation",
            entity_id=locked.id,
            result=result,
            proposed={"target_price": target, "walk_away_price": walk_away},
        )

    locked.target_price = target
    locked.walk_away_price = walk_away
    await session.flush()


DRAFT_JOB = "draft_ask"
# A buyer is waiting on it, so it runs ahead of imports and extraction.
DRAFT_JOB_PRIORITY = 20
# A draft whose job never reported back (worker down, job dead) stops blocking a new one.
DRAFT_STALE_AFTER = timedelta(minutes=10)


def is_drafting(negotiation: Negotiation, now: datetime | None = None) -> bool:
    """Whether the draft_ask job is still expected to write this negotiation's next ask."""

    requested = negotiation.draft_requested_at
    return requested is not None and (now or datetime.now(UTC)) - requested < DRAFT_STALE_AFTER


async def _require_draftable(session: AsyncSession, negotiation: Negotiation) -> None:
    """Refuse a draft the way the synchronous endpoint did: target, autonomy, then state."""

    if negotiation.target_price is None:
        raise Conflict(
            "Negotiation has no target price",
            type="negotiation_target_missing",
            title="Negotiation target is required",
        )
    await autonomy.require(session, negotiation.tenant_id, "draft", what="drafting an ask")
    state = NegotiationState(negotiation.state)
    if (state, Event.DRAFT) not in TRANSITIONS:
        raise Conflict(f"{state} + {Event.DRAFT}", type="illegal_transition")


async def request_draft(
    session: AsyncSession,
    negotiation: Negotiation,
    actor: Principal,
    *,
    buyer_name: str,
    tenant_name: str,
) -> Negotiation:
    """Queue the next ask's draft; the model call runs in the draft_ask job (#754).

    Refuses now what the job would refuse, so the buyer hears it at once, and
    refuses a second request while one is in flight.
    """

    locked = await session.scalar(
        select(Negotiation)
        .where(Negotiation.id == negotiation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise NotFound(f"Negotiation {negotiation.id} was not found")
    await _require_draftable(session, locked)
    now = datetime.now(UTC)
    if is_drafting(locked, now):
        raise Conflict(
            "The next ask is already being drafted",
            type="draft_in_progress",
            title="Draft in progress",
        )
    locked.draft_requested_at = now
    locked.draft_error = None
    await session.flush()
    await enqueue(
        session,
        DRAFT_JOB,
        {
            "negotiation_id": str(locked.id),
            "requested_at": now.isoformat(),
            "actor": actor.model_dump(mode="json"),
            "buyer_name": buyer_name,
            "tenant_name": tenant_name,
        },
        idempotency_key=f"{DRAFT_JOB}:{locked.id}:{now.isoformat()}",
        tenant_id=locked.tenant_id,
        priority=DRAFT_JOB_PRIORITY,
    )
    await audit(
        session,
        action="negotiation.draft_requested",
        entity_type="negotiation",
        entity_id=locked.id,
        after={"draft_requested_at": now.isoformat()},
        actor=actor,
    )
    return locked


async def draft_ask(  # noqa: PLR0913 -- every keyword is a distinct draft-request field
    session: AsyncSession,
    negotiation: Negotiation,
    provider: Provider,
    actor: Principal,
    *,
    buyer_name: str,
    tenant_name: str,
) -> tuple[Negotiation, NegotiationMessage]:
    """Draft the next supplier-facing ask; block it rather than editing a bad claim.

    The walk-away price never reaches this call: only ``target_price`` and the
    evidence ``build_for_message`` already allowed (golden rule 2) go to the
    model. ``draft_checks`` then verifies the model's own output -- every
    number in ``body`` covered by a claim, every claim citing a listed id --
    before the message is ever marked ``draft`` instead of ``blocked``.

    No row lock is held across the model call (#754): the negotiation is read,
    the model drafts, and only then is the row locked and checked unchanged
    before anything is written. Every refusal here comes before any write.
    """

    await _require_draftable(session, negotiation)
    seen = (negotiation.state, negotiation.round, negotiation.target_price)
    target_price = cast("Decimal", negotiation.target_price)  # _require_draftable checked it
    evidence = await evidence_service.build_for_message(session, negotiation)
    message_id = uuid7()
    result = await draft_ask_ai.draft(
        provider,
        negotiation,
        evidence,
        target_price,
        negotiation.round,
        buyer_name,
        tenant_name,
        subject_id=message_id,
        case=str(message_id),
    )
    drafted = result.value

    locked = await session.scalar(
        select(Negotiation)
        .where(Negotiation.id == negotiation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise NotFound(f"Negotiation {negotiation.id} was not found")
    if (locked.state, locked.round, locked.target_price) != seen:
        raise Conflict(
            "The negotiation changed while its ask was drafted",
            type="negotiation_changed",
            title="Negotiation changed",
        )

    outside = numbers_outside_claims(drafted.body, drafted.claims)
    disallowed_ids = {
        claim.evidence_id
        for claim in claims_reference_allowed_evidence(
            drafted.claims, draft_ask_ai.allowed_evidence_ids(evidence)
        )
    }
    disallowed = [claim for claim in drafted.claims if claim.evidence_id in disallowed_ids]
    ok = not outside and not disallowed
    converted = draft_claims.convert(drafted.claims, evidence)
    for item in converted:
        if item.evidence is None:
            continue
        await evidence_service.link(
            session,
            subject_type=EvidenceSubjectType.CLAIM,
            subject_id=item.claim.id,
            evidence_id=item.evidence.evidence_id,
            role=item.evidence.role,
        )

    message = NegotiationMessage(
        id=message_id,
        tenant_id=locked.tenant_id,
        negotiation_id=locked.id,
        round=locked.round,
        direction="out",
        status="draft" if ok else "blocked",
        body=drafted.body,
        claims=[draft_claims.to_json(item.claim) for item in converted],
    )
    session.add(message)
    await session.flush()

    firewall_result = await firewall.check(
        session,
        message_text=drafted.body,
        claims=[item.claim for item in converted],
        context=FirewallContext(
            negotiation_message_id=message.id,
            excluded_evidence_ids=frozenset(item.evidence_id for item in evidence.excluded),
            target_price=locked.target_price,
        ),
    )
    message.status = "draft" if firewall_result.ok else "blocked"
    if message.firewall_result is not None and (outside or disallowed):
        message.firewall_result = {
            **message.firewall_result,
            "numbers_outside_claims": outside,
            "disallowed_claims": [claim.model_dump(mode="json") for claim in disallowed],
        }
    await session.flush()

    locked.draft_requested_at = None
    locked.draft_error = None
    updated = await transition(session, locked, Event.DRAFT, actor, message=message)

    await audit(
        session,
        action="negotiation_message.draft",
        entity_type="negotiation_message",
        entity_id=message.id,
        after=cast("dict[str, object]", snapshot(message)),
        actor=actor,
    )

    return updated, message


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
        # Asking again answers the counter: a pending accept of it no longer applies.
        await _withdraw_pending(session, message, actor)
    return locked, recommendation


async def _withdraw_pending(
    session: AsyncSession, message: NegotiationMessage, actor: Principal
) -> None:
    approval = await approvals_service.latest_for(session, message)
    if approval is not None and approval.status == ApprovalStatus.PENDING.value:
        await approvals_service.withdraw(session, approval, actor)


async def default_agreed_from(
    session: AsyncSession, negotiation: Negotiation, message: NegotiationMessage
) -> date:
    """The day an accepted counter's price starts unless the buyer picks another (#785).

    The supplier's own start date when the reply's classification carries one
    (``effective_from``; the classifier does not extract it yet), else today in
    the tenant's timezone, the day of acceptance.
    """

    stated = (message.classification or {}).get("effective_from")
    if isinstance(stated, str):
        try:
            return date.fromisoformat(stated)
        except ValueError:
            pass
    settings = await get_or_create_settings(session, negotiation.tenant_id)
    try:
        zone = ZoneInfo(settings.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    return datetime.now(zone).date()


@dataclasses.dataclass(frozen=True, slots=True)
class CounterFacts:
    """The supplier's counter as the workspace states it (#785), every number from here."""

    message: NegotiationMessage
    price: Decimal
    # Signed percent of the target, one place: 1.5 reads "1.5% above your target".
    pct_from_target: Decimal | None
    # Policy routes accepting it to a person, not to auto ("needs approval").
    accept_needs_approval: bool
    agreed_from_default: date


async def counter_facts(session: AsyncSession, negotiation: Negotiation) -> CounterFacts:
    """Read a ``COUNTER`` negotiation's counter, its distance from the target and its routing."""

    message = await _latest_counter_message(session, negotiation)
    price = _counter_price(message)
    routing = await approvals_service.accept_routing(session, negotiation, message, price)
    return CounterFacts(
        message=message,
        price=price,
        pct_from_target=(
            None
            if negotiation.target_price is None
            else pct_from_target(price, negotiation.target_price)
        ),
        accept_needs_approval=routing.status is ApprovalStatus.PENDING,
        agreed_from_default=await default_agreed_from(session, negotiation, message),
    )


async def accept_counter(
    session: AsyncSession,
    negotiation: Negotiation,
    actor: Principal,
    *,
    agreed_from: date | None = None,
) -> tuple[Negotiation, NegotiationMessage, Approval]:
    """Ask for approval to accept the latest counter; the agreement waits on it (#785).

    The approval is routed like an ask. Only once it is approved (or policy
    routes it to auto) does the counter become the agreed price from
    ``agreed_from`` and the negotiation move to ``ACCEPT``.
    """

    locked = await _locked(session, negotiation)
    _require_transition(locked, Event.ACCEPT_COUNTER)
    message = await _latest_counter_message(session, locked)
    approval = await approvals_service.request_accept(
        session,
        locked,
        message,
        counter_price=_counter_price(message),
        agreed_from=agreed_from or await default_agreed_from(session, locked, message),
        actor=actor,
    )
    await session.refresh(locked)
    return locked, message, approval


_CLASSIFY_EVENTS: dict[str, Event] = {
    "accept": Event.CLASSIFY_ACCEPT,
    "counter": Event.CLASSIFY_COUNTER,
    "reject": Event.CLASSIFY_REJECT,
}


async def reclassify_counter(
    session: AsyncSession,
    negotiation: Negotiation,
    *,
    kind: Literal["accept", "counter", "reject"],
    counter_price: Decimal | None,
    actor: Principal,
) -> tuple[Negotiation, NegotiationMessage]:
    """Read the supplier's counter again as the buyer says it is ("Not a counter?", #785).

    The counter goes back to ``SUPPLIER_RESPONSE`` and the same classify event a
    person's review answer fires reads it again, both audited. A corrected
    counter price lands like the manual review path's; an acceptance is of the
    ask as sent, at the current target. The supplier's quoted words are kept as
    the written evidence; a pending accept of the old reading is withdrawn.
    """

    if kind == "counter" and counter_price is None:
        raise ValidationFailed(
            "A counter needs the price the supplier named",
            type="counter_price_required",
            title="Counter price is required",
        )
    locked = await _locked(session, negotiation)
    _require_transition(locked, Event.RECLASSIFY)
    message = await _latest_counter_message(session, locked)
    previous = dict(message.classification or {})
    classification: dict[str, object] = {
        "kind": kind,
        "source": "manual",
        "reclassified_from": previous.get("kind"),
    }
    if isinstance(previous.get("quoted_span"), str):
        classification["quoted_span"] = previous["quoted_span"]
    if kind == "counter" and counter_price is not None:
        # Import lazily: the classify_reply job's module imports the review service.
        from app.jobs.classify_reply import normalize_reply_price  # noqa: PLC0415

        raw_currency = previous.get("currency")
        raw_incoterm = previous.get("incoterm")
        normalized = await normalize_reply_price(
            session,
            locked,
            counter_price,
            raw_currency if isinstance(raw_currency, str) else locked.currency,
            datetime.now(UTC).date(),
            raw_incoterm if isinstance(raw_incoterm, str) else None,
            None,
        )
        classification["counter_price"] = str(
            normalized.landed_unit_price
            if isinstance(normalized, NormalizedPrice)
            else counter_price
        )
    elif kind == "accept" and locked.target_price is not None:
        classification["counter_price"] = str(locked.target_price)

    locked = await transition(
        session, locked, Event.RECLASSIFY, actor, message=message, previous=previous
    )
    await _withdraw_pending(session, message, actor)
    message.classification = classification
    await session.flush()
    locked = await transition(session, locked, _CLASSIFY_EVENTS[kind], actor, message=message)
    return locked, message


def _is_written_confirmation(message: NegotiationMessage) -> bool:
    """Whether one inbound message is usable written evidence of acceptance."""

    classification = message.classification or {}
    if classification.get("kind") == "accept" and classification.get("quoted_span"):
        return True
    return classification.get("written_confirmation") is True


def _confirmation_message(
    negotiation: Negotiation, confirmation_message_id: UUID | None
) -> NegotiationMessage | None:
    """The inbound message that stands as written confirmation, if any.

    Picks the caller's explicit ``confirmation_message_id`` when given (only
    if it is actually usable evidence), otherwise the latest one.
    """

    candidates = [
        message
        for message in negotiation.messages
        if message.direction == "in" and _is_written_confirmation(message)
    ]
    if confirmation_message_id is not None:
        return next((m for m in candidates if m.id == confirmation_message_id), None)
    return candidates[-1] if candidates else None


def _message_price(message: NegotiationMessage) -> Decimal | None:
    raw = (message.classification or {}).get("counter_price")
    if not isinstance(raw, str):
        return None
    try:
        price = Decimal(raw)
    except InvalidOperation:
        return None
    return price if price.is_finite() and price > 0 else None


def _latest_counter_price(negotiation: Negotiation) -> Decimal | None:
    for message in reversed(negotiation.messages):
        if message.direction == "in" and (message.classification or {}).get("kind") == "counter":
            return _message_price(message)
    return None


def _price_range(
    negotiation: Negotiation, counter_price: Decimal | None
) -> tuple[Decimal, Decimal]:
    """The counter-or-target range a manually recorded agreed price must fall in."""

    high = counter_price if counter_price is not None else negotiation.walk_away_price
    bounds = [value for value in (negotiation.target_price, high) if value is not None]
    if len(bounds) < 2:  # noqa: PLR2004 -- both a low and a high bound are required, not a count
        raise Conflict(
            "Negotiation has no target and walk-away prices",
            type="negotiation_targets_missing",
            title="Negotiation targets are required",
        )
    return min(bounds), max(bounds)


async def _agreement_approval(session: AsyncSession, negotiation: Negotiation) -> Approval | None:
    """The approval behind the agreed price: an approved counter accept (#785), else the
    approval that authorised the most recently sent ask."""

    subject_ids = [
        message.id
        for message in negotiation.messages
        if message.direction == "in" or message.status == "sent"
    ]
    if not subject_ids:
        return None
    return cast(
        "Approval | None",
        await session.scalar(
            select(Approval)
            .where(
                Approval.tenant_id == negotiation.tenant_id,
                Approval.subject_type == "negotiation_message",
                Approval.subject_id.in_(subject_ids),
                Approval.status.in_((ApprovalStatus.APPROVED.value, ApprovalStatus.AUTO.value)),
            )
            .order_by(Approval.created_at.desc(), Approval.id.desc())
            .limit(1)
        ),
    )


async def _resolve_won_evidence(
    session: AsyncSession,
    negotiation: Negotiation,
    *,
    agreed_price: Decimal | None,
    confirmation_message_id: UUID | None,
    manual_evidence_document_id: UUID | None,
) -> tuple[Decimal, list[UUID], tuple[EvidenceSourceType, str]]:
    """The agreed price, its source ids and the acceptance to cite, or a 422 without one."""

    confirmation = _confirmation_message(negotiation, confirmation_message_id)
    evidence_ids: list[UUID]
    resolved_price: Decimal | None
    citation: tuple[EvidenceSourceType, str] | None = None

    if confirmation is not None:
        resolved_price = agreed_price if agreed_price is not None else _message_price(confirmation)
        evidence_ids = [confirmation.id]
        span = (confirmation.classification or {}).get("quoted_span")
        quote = span if isinstance(span, str) and span.strip() else confirmation.body
        citation = (EvidenceSourceType.NEGOTIATION_MESSAGE, quote)
    elif manual_evidence_document_id is not None and agreed_price is not None:
        document = await session.get(Document, manual_evidence_document_id)
        if document is None or document.tenant_id != negotiation.tenant_id:
            raise NotFound(f"Document {manual_evidence_document_id} was not found")
        resolved_price = agreed_price
        evidence_ids = [manual_evidence_document_id]
        citation = (EvidenceSourceType.DOCUMENT, document.filename or "Uploaded document")
    else:
        resolved_price = None
        evidence_ids = []

    if resolved_price is None or citation is None:
        raise ValidationFailed(
            "won requires a written confirmation message, or manual evidence with an agreed price",
            type="won_requires_confirmation",
            title="Won requires confirmation",
        )

    if agreed_price is not None:
        low, high = _price_range(negotiation, _latest_counter_price(negotiation))
        if not (low <= resolved_price <= high):
            raise ValidationFailed(
                "agreed_price must fall within the counter or target range",
                type="manual_price_out_of_range",
                title="Manual price out of range",
            )

    return resolved_price, evidence_ids, citation


async def close(  # noqa: PLR0913 -- every keyword is a distinct close-request field
    session: AsyncSession,
    negotiation: Negotiation,
    *,
    outcome: Literal["won", "lost"],
    agreed_price: Decimal | None,
    confirmation_message_id: UUID | None,
    manual_evidence_document_id: UUID | None,
    note: str | None,
    actor: Principal,
) -> tuple[Negotiation, SavingsEvent]:
    """Close a negotiation, recording the agreed savings event fields when won.

    Won never proceeds without written or uploaded evidence (golden rule 6):
    a written confirmation message, or a manually uploaded document paired
    with an agreed price inside the counter-or-target range. The agreed
    savings figure always comes from ``rules.savings.agreed``, never
    recomputed by hand; realized value is untouched here, that is #265's job.
    """

    locked = await session.scalar(
        select(Negotiation)
        .where(Negotiation.id == negotiation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise NotFound(f"Negotiation {negotiation.id} was not found")

    savings_event = await session.scalar(
        select(SavingsEvent).where(
            SavingsEvent.tenant_id == locked.tenant_id,
            SavingsEvent.negotiation_id == locked.id,
        )
    )
    if savings_event is None:
        raise Conflict(
            f"Negotiation {locked.id} has no savings event",
            type="savings_event_missing",
            title="Savings event is required",
        )

    opportunity: Opportunity | None = None
    before_opportunity: dict[str, object] | None = None
    if locked.opportunity_id is not None:
        opportunity = await session.get(Opportunity, locked.opportunity_id)
        if opportunity is not None:
            before_opportunity = cast("dict[str, object]", snapshot(opportunity))

    before_savings = cast("dict[str, object]", snapshot(savings_event))

    if outcome == "won":
        resolved_price, evidence_ids, (source_type, quote) = await _resolve_won_evidence(
            session,
            locked,
            agreed_price=agreed_price,
            confirmation_message_id=confirmation_message_id,
            manual_evidence_document_id=manual_evidence_document_id,
        )
        approval = await _agreement_approval(session, locked)
        savings_delta = agreed_savings_of(
            savings_event.baseline_price,
            resolved_price,
            savings_event.quantity,
            savings_event.currency,
        )
        await savings_service.mark_agreed(
            session,
            savings_event,
            agreed_price=resolved_price,
            agreed_savings=savings_delta,
            evidence_ids=evidence_ids,
            approval_id=None if approval is None else approval.id,
            actor=actor,
        )
        await savings_service.cite(
            session,
            savings_event,
            role=EvidenceRole.ACCEPTANCE,
            source_type=source_type,
            source_id=evidence_ids[0],
            quoted_text=quote,
            actor=actor,
        )
        if opportunity is not None:
            opportunity.status = OpportunityStatus.WON.value
        updated = await transition(session, locked, Event.CLOSE_WON, actor, note=note)
    else:
        await savings_service.cancel(session, savings_event, "negotiation_lost", actor=actor)
        if opportunity is not None:
            opportunity.status = OpportunityStatus.LOST.value
        updated = await transition(session, locked, Event.CLOSE_LOST, actor, note=note)

    await approvals_service.cancel_pending(session, updated, actor)
    await session.flush()
    await session.refresh(updated)
    await session.refresh(savings_event)

    if opportunity is not None:
        await session.refresh(opportunity)
        await audit(
            session,
            action=f"opportunity.{outcome}",
            entity_type="opportunity",
            entity_id=opportunity.id,
            before=before_opportunity,
            after=cast("dict[str, object]", snapshot(opportunity)),
            actor=actor,
        )
    await audit(
        session,
        action="savings_event.close",
        entity_type="savings_event",
        entity_id=savings_event.id,
        before=before_savings,
        after=cast("dict[str, object]", snapshot(savings_event)),
        actor=actor,
    )

    return updated, savings_event


__all__ = [
    "CounterFacts",
    "accept_counter",
    "close",
    "counter_facts",
    "create_from_opportunity",
    "default_agreed_from",
    "draft_ask",
    "edit_target",
    "reassess_counter",
    "reclassify_counter",
    "set_target",
]
