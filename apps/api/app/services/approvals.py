"""The approval engine: route a submitted ask to auto or a human, then decide.

``request`` computes the deterministic risk tier (#250) and policy result
(#249) for a negotiation message, submits the negotiation through the FSM
(#251, which enforces the firewall guard), and creates the one approval row
per submission that CLAUDE.md golden rule 5 requires. ``request_accept`` routes
a buyer's acceptance of a supplier counter the same way (#785): its subject is
the counter message, and the agreement is recorded only once it is approved.
``decide`` is the only place an approval moves out of ``pending`` to a
decision, and it never lets a requester decide their own high-impact item;
``withdraw`` and ``cancel_pending`` set aside one nobody needs any more.
"""

import dataclasses
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.permissions import Permission, has
from app.auth.principal import Principal
from app.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.models.approval import Approval, ApprovalStatus
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState, RiskTier
from app.models.negotiation_policy import NegotiationPolicy
from app.models.supplier import Supplier
from app.models.tenant import Role
from app.rules import policy as policy_rules
from app.rules import risk as risk_rules
from app.rules.claim_verify import ClaimKind
from app.services.audit import audit, snapshot
from app.services.negotiation_fsm import Event, transition
from app.services.negotiation_guards import raise_if_baseline_changed
from app.services.policy import base_currency, get_or_create_policy

Decision = Literal["approve", "reject"]
ApprovalAction = Literal["send_ask", "accept_counter"]

# ``subject_snapshot["action"]`` of an approval to accept a supplier counter (#785).
ACCEPT_COUNTER: ApprovalAction = "accept_counter"

# Numeric(18, 6), the scale of ``Negotiation.target_price``.
_PRICE_SCALE = Decimal("0.000001")

_TIER_PERMISSION: dict[RiskTier, Permission] = {
    RiskTier.LOW: Permission.APPROVAL_DECIDE_MEDIUM,
    RiskTier.MEDIUM: Permission.APPROVAL_DECIDE_MEDIUM,
    RiskTier.HIGH: Permission.APPROVAL_DECIDE_HIGH,
    RiskTier.CRITICAL: Permission.APPROVAL_DECIDE_CRITICAL,
}


@dataclass(frozen=True, slots=True)
class _ClaimFacts:
    """The typed facts read off ``NegotiationMessage.claims`` for one submit."""

    payment_terms_days: int = 0
    volume_commitment_units: Decimal | None = None
    contract_change: bool = False
    prepayment_terms: bool = False
    purchase_order_creation: bool = False
    has_ask: bool = False
    has_numeric_claims: bool = False
    cites_contract: bool = False


def _read_claims(claims: list[object]) -> _ClaimFacts:
    payment_terms_days = 0
    has_ask = False
    # Every persisted rules-layer claim has a validated number, so a non-empty
    # claims list is the numeric signal used by the risk fallback.
    has_numeric_claims = bool(claims)

    # ClaimKind currently carries only present/derived/target and no action
    # metadata for payment terms, contract, volume, prepayment, PO or contract
    # citation facts. Keep those facts explicitly unset until the negotiation
    # context gains real signals; do not infer them from untrusted claim text.
    volume_commitment_units: Decimal | None = None
    contract_change = False
    prepayment_terms = False
    purchase_order_creation = False
    cites_contract = False

    for raw in claims:
        if not isinstance(raw, dict):
            continue
        kind = raw.get("kind")
        if kind == ClaimKind.TARGET.value:
            has_ask = True

    return _ClaimFacts(
        payment_terms_days=payment_terms_days,
        volume_commitment_units=volume_commitment_units,
        contract_change=contract_change,
        prepayment_terms=prepayment_terms,
        purchase_order_creation=purchase_order_creation,
        has_ask=has_ask,
        has_numeric_claims=has_numeric_claims,
        cites_contract=cites_contract,
    )


def _build_action(
    negotiation: Negotiation, message: NegotiationMessage
) -> tuple[risk_rules.RiskAction, risk_rules.MessageFacts]:
    """Build the typed action and message facts a submitted draft carries.

    A message with no ask and no numeric claim is informational (a
    ``ProposedSend``); a target claim is a price ask (a ``ProposedAsk``)
    against the negotiation's current target.
    """

    facts = _read_claims(message.claims)
    message_facts = risk_rules.MessageFacts(
        has_numeric_claims=facts.has_numeric_claims,
        cites_contract=facts.cites_contract,
        has_ask=facts.has_ask,
    )

    is_price_action = (
        facts.has_ask
        or facts.contract_change
        or facts.volume_commitment_units is not None
        or facts.prepayment_terms
        or facts.purchase_order_creation
    )
    if not is_price_action:
        return policy_rules.ProposedSend(risk_tier=""), message_facts

    if negotiation.target_price is None:
        raise ValidationFailed(
            "Negotiation has no target price to submit an ask for",
            type="target_price_missing",
            title="Target price is missing",
        )
    action = policy_rules.ProposedAsk(
        target_price=negotiation.target_price,
        # The deterministic landed price set_target stored, never a number from the
        # model's draft: the first cited figure used to set the tier (#627).
        reference_price=negotiation.reference_price,
        payment_terms_days=facts.payment_terms_days,
        volume_commitment_units=facts.volume_commitment_units,
        contract_change=facts.contract_change,
        prepayment_terms=facts.prepayment_terms,
        purchase_order_creation=facts.purchase_order_creation,
    )
    return action, message_facts


def _supplier_facts(supplier: Supplier) -> policy_rules.SupplierFacts:
    # ponytail: strategic and spend_12m default to unset/empty until a
    # strategic-supplier field and spend history are wired to negotiations;
    # only the concession trigger is currently reachable through submit;
    # unsupported commitment signals remain explicitly unset in _read_claims.
    return policy_rules.SupplierFacts(
        score=int(supplier.score) if supplier.score is not None else None,
        strategic=False,
        spend_12m={},
    )


def _decimal_safe(value: object) -> object:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: _decimal_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_decimal_safe(item) for item in value]
    return value


def _policy_result_json(result: policy_rules.PolicyResult) -> dict[str, object]:
    return cast("dict[str, object]", _decimal_safe(dataclasses.asdict(result)))


def _risk_assessment_json(assessment: risk_rules.RiskAssessment) -> dict[str, object]:
    return {"tier": assessment.tier.value, "reasons": list(assessment.reasons)}


def subject_snapshot(negotiation: Negotiation, message: NegotiationMessage) -> dict[str, object]:
    """The terms an approval is requested for, frozen onto its row (#633)."""

    price = negotiation.target_price
    return {
        "message_id": str(message.id),
        "supplier_id": str(negotiation.supplier_id),
        "canonical_item_id": str(negotiation.canonical_item_id),
        "target_price": None if price is None else str(price.quantize(_PRICE_SCALE)),
        "currency": negotiation.currency,
    }


def action_of(approval: Approval) -> ApprovalAction:
    """What an approval decides: sending an ask, or accepting a supplier counter."""

    return (
        ACCEPT_COUNTER if approval.subject_snapshot.get("action") == ACCEPT_COUNTER else "send_ask"
    )


def _routing_status(
    tier: risk_rules.RiskTier,
    policy: NegotiationPolicy,
    policy_result: policy_rules.PolicyResult,
) -> ApprovalStatus:
    """Route a computed tier to auto or pending.

    High and critical are never auto, regardless of tenant settings. A
    policy violation always forces a human decision, even for a tier whose
    settings would otherwise auto-approve it.
    """

    if not policy_result.ok:
        return ApprovalStatus.PENDING
    if tier is risk_rules.RiskTier.LOW:
        return ApprovalStatus.AUTO if policy.auto_send_low_risk else ApprovalStatus.PENDING
    if tier is risk_rules.RiskTier.MEDIUM:
        if policy.medium_requires_approval:
            return ApprovalStatus.PENDING
        return ApprovalStatus.AUTO
    return ApprovalStatus.PENDING


async def request(session: AsyncSession, message: NegotiationMessage, actor: Principal) -> Approval:
    """Compute risk and policy for a drafted ask, submit it, and route its approval."""

    negotiation = await session.get(Negotiation, message.negotiation_id)
    if negotiation is None:
        raise NotFound(f"Negotiation {message.negotiation_id} was not found")
    await raise_if_baseline_changed(session, negotiation)
    supplier = await session.get(Supplier, negotiation.supplier_id)
    if supplier is None:
        raise NotFound(f"Supplier {negotiation.supplier_id} was not found")

    policy_row = await get_or_create_policy(session, negotiation.tenant_id)
    action, message_facts = _build_action(negotiation, message)
    supplier_facts = _supplier_facts(supplier)
    policy_context = policy_rules.PolicyContext(walk_away_price=negotiation.walk_away_price)

    risk_assessment = risk_rules.tier(
        action,
        policy_row,
        supplier_facts,
        message_facts,
        base_currency=await base_currency(session, negotiation.tenant_id),
    )
    policy_result = policy_rules.evaluate(action, policy_row, supplier_facts, policy_context)

    # Raises Conflict (409) when the firewall has not cleared this message.
    negotiation = await transition(session, negotiation, Event.SUBMIT, actor, message=message)

    # The negotiation carries the tier of its latest submitted ask (#634).
    before_tier = cast("dict[str, object]", snapshot(negotiation))
    negotiation.risk_tier = risk_assessment.tier.value
    await session.flush()
    await session.refresh(negotiation)
    await audit(
        session,
        action="negotiation.risk_tier",
        entity_type="negotiation",
        entity_id=negotiation.id,
        before=before_tier,
        after=cast("dict[str, object]", snapshot(negotiation)),
        actor=actor,
    )

    status = _routing_status(risk_assessment.tier, policy_row, policy_result)
    approval = Approval.new(
        tenant_id=negotiation.tenant_id,
        subject_type="negotiation_message",
        subject_id=message.id,
        risk_tier=RiskTier(risk_assessment.tier.value),
        requested_by=actor.user_id,
        reason="",
        policy_result=_policy_result_json(policy_result),
        risk_assessment=_risk_assessment_json(risk_assessment),
        subject_snapshot=subject_snapshot(negotiation, message),
        status=status,
    )
    session.add(approval)

    if status is ApprovalStatus.AUTO:
        message.status = "approved"

    await session.flush()
    await session.refresh(approval)
    await audit(
        session,
        action="approval.requested",
        entity_type="approval",
        entity_id=approval.id,
        before=None,
        after=cast("dict[str, object]", snapshot(approval)),
        actor=actor,
    )
    await session.flush()
    return approval


@dataclass(frozen=True, slots=True)
class AcceptRouting:
    """How accepting a counter would be decided: its tier, its policy result, auto or a person."""

    risk: risk_rules.RiskAssessment
    policy: policy_rules.PolicyResult
    status: ApprovalStatus


async def accept_routing(
    session: AsyncSession,
    negotiation: Negotiation,
    message: NegotiationMessage,
    counter_price: Decimal,
) -> AcceptRouting:
    """Tier and policy for accepting ``counter_price``, routed exactly like an ask.

    The workspace reads this before the buyer clicks ("needs approval") and
    ``request_accept`` routes the real request with it, so the two never differ.
    """

    supplier = await session.get(Supplier, negotiation.supplier_id)
    if supplier is None:
        raise NotFound(f"Supplier {negotiation.supplier_id} was not found")
    policy_row = await get_or_create_policy(session, negotiation.tenant_id)
    raw_terms = (message.classification or {}).get("terms_days")
    action = policy_rules.ProposedAccept(
        counter_price=counter_price,
        reference_price=negotiation.reference_price,
        terms_days=raw_terms if isinstance(raw_terms, int) else 0,
    )
    supplier_facts = _supplier_facts(supplier)
    risk_assessment = risk_rules.tier(
        action,
        policy_row,
        supplier_facts,
        risk_rules.MessageFacts(has_numeric_claims=True),
        base_currency=await base_currency(session, negotiation.tenant_id),
    )
    policy_result = policy_rules.evaluate(
        action,
        policy_row,
        supplier_facts,
        policy_rules.PolicyContext(walk_away_price=negotiation.walk_away_price),
    )
    return AcceptRouting(
        risk=risk_assessment,
        policy=policy_result,
        status=_routing_status(risk_assessment.tier, policy_row, policy_result),
    )


async def latest_for(session: AsyncSession, message: NegotiationMessage) -> Approval | None:
    """The most recent approval requested for one negotiation message."""

    return cast(
        "Approval | None",
        await session.scalar(
            select(Approval)
            .where(
                Approval.tenant_id == message.tenant_id,
                Approval.subject_type == "negotiation_message",
                Approval.subject_id == message.id,
            )
            .order_by(Approval.created_at.desc(), Approval.id.desc())
            .limit(1)
        ),
    )


async def request_accept(  # noqa: PLR0913 -- every keyword is a distinct accept-request field
    session: AsyncSession,
    negotiation: Negotiation,
    message: NegotiationMessage,
    *,
    counter_price: Decimal,
    agreed_from: date,
    actor: Principal,
) -> Approval:
    """Ask to accept a supplier's counter at ``counter_price`` from ``agreed_from`` (#785).

    Routed by the same risk tiers and policy as an ask. A pending request for
    the same counter is withdrawn first, so asking again with another start
    date supersedes it. An auto-routed accept is recorded at once.
    """

    await raise_if_baseline_changed(session, negotiation)
    routing = await accept_routing(session, negotiation, message, counter_price)
    previous = await latest_for(session, message)
    if previous is not None and previous.status == ApprovalStatus.PENDING.value:
        await withdraw(session, previous, actor)

    approval = Approval.new(
        tenant_id=negotiation.tenant_id,
        subject_type="negotiation_message",
        subject_id=message.id,
        risk_tier=RiskTier(routing.risk.tier.value),
        requested_by=actor.user_id,
        reason="",
        policy_result=_policy_result_json(routing.policy),
        risk_assessment=_risk_assessment_json(routing.risk),
        subject_snapshot={
            "action": ACCEPT_COUNTER,
            "message_id": str(message.id),
            "supplier_id": str(negotiation.supplier_id),
            "canonical_item_id": str(negotiation.canonical_item_id),
            "target_price": str(counter_price.quantize(_PRICE_SCALE)),
            "currency": negotiation.currency,
            "agreed_from": agreed_from.isoformat(),
        },
        status=routing.status,
    )
    session.add(approval)
    await session.flush()
    await session.refresh(approval)
    await audit(
        session,
        action="approval.requested",
        entity_type="approval",
        entity_id=approval.id,
        before=None,
        after=cast("dict[str, object]", snapshot(approval)),
        actor=actor,
    )
    if routing.status is ApprovalStatus.AUTO:
        await _record_agreement(session, negotiation, message, approval, actor)
    await session.flush()
    return approval


async def _record_agreement(
    session: AsyncSession,
    negotiation: Negotiation,
    message: NegotiationMessage,
    approval: Approval,
    actor: Principal,
) -> None:
    """Apply a decided accept: the counter is the agreed price from its start date.

    The counter message becomes the written confirmation ``close`` cites, and
    the FSM's ``accept_counter`` guard re-reads this approval before it moves.
    """

    terms = approval.subject_snapshot
    classification = dict(message.classification or {})
    classification["written_confirmation"] = True
    classification["written_confirmation_reference"] = str(message.id)
    message.classification = classification
    negotiation.target_price = Decimal(str(terms["target_price"]))
    negotiation.agreed_from = date.fromisoformat(str(terms["agreed_from"]))
    await session.flush()
    await transition(
        session, negotiation, Event.ACCEPT_COUNTER, actor, message=message, approval_id=approval.id
    )


def allowed_actions(approval: Approval, actor: Principal) -> list[Decision]:
    """Decisions ``actor`` may take on ``approval`` right now.

    The single source of truth for who may approve or reject a row: the API
    serializes this onto every ``ApprovalOut`` so the web client never
    re-derives permission or self-decision rules on its own (a client-side
    copy would drift from this the first time either rule changes).
    """

    if approval.status != ApprovalStatus.PENDING.value:
        return []
    tier = RiskTier(approval.risk_tier)
    if not has(actor, _TIER_PERMISSION[tier]):
        return []
    is_requester = approval.requested_by == actor.user_id
    if is_requester and tier in (RiskTier.HIGH, RiskTier.CRITICAL):
        return []
    if is_requester and tier is RiskTier.MEDIUM and actor.role is not Role.ADMIN:
        return []
    return ["approve", "reject"]


def _check_decision_allowed(approval: Approval, actor: Principal, decision: Decision) -> None:
    if decision not in allowed_actions(approval, actor):
        tier = RiskTier(approval.risk_tier)
        permission = _TIER_PERMISSION[tier]
        if not has(actor, permission):
            raise Forbidden(f"requires {permission.value}")
        raise Forbidden(f"actor may not {decision} this {tier.value} approval")


async def decide(
    session: AsyncSession,
    approval: Approval,
    decision: Decision,
    actor: Principal,
    reason: str | None,
) -> Approval:
    """Approve or reject one pending approval, enforcing role and self-decision rules."""

    if approval.status != ApprovalStatus.PENDING.value:
        raise Conflict(
            f"Approval {approval.id} is already {approval.status}",
            type="approval_already_decided",
            title="Approval is already decided",
        )
    if decision == "reject" and (reason is None or not reason.strip()):
        raise ValidationFailed(
            "A rejection requires a reason",
            type="reject_reason_required",
            title="Reject reason is required",
        )

    _check_decision_allowed(approval, actor, decision)

    message = await session.get(NegotiationMessage, approval.subject_id)
    if message is None:
        raise NotFound(f"Negotiation message {approval.subject_id} was not found")
    negotiation = await session.get(Negotiation, message.negotiation_id)
    if negotiation is None:
        raise NotFound(f"Negotiation {message.negotiation_id} was not found")
    if negotiation.state == NegotiationState.CLOSED.value:
        raise Conflict(
            f"Negotiation {negotiation.id} is closed",
            type="negotiation_closed",
            title="Negotiation is closed",
        )

    before = cast("dict[str, object]", snapshot(approval))
    approval.decided_by = actor.user_id
    approval.decided_at = datetime.now(UTC)
    accepting = action_of(approval) == ACCEPT_COUNTER

    if decision == "approve":
        approval.status = ApprovalStatus.APPROVED.value
        if reason is not None and reason.strip():
            approval.reason = reason
        if accepting:
            await session.flush()
            await _record_agreement(session, negotiation, message, approval, actor)
        else:
            message.status = "approved"
            await transition(session, negotiation, Event.APPROVE, actor)
    else:
        approval.status = ApprovalStatus.REJECTED.value
        approval.reason = cast("str", reason)
        # A rejected accept leaves the counter open: ask again, accept later, or close.
        if not accepting:
            message.status = "draft"
            await transition(session, negotiation, Event.REJECT_APPROVAL, actor)

    await session.flush()
    await session.refresh(approval)
    await audit(
        session,
        action="approval.decided",
        entity_type="approval",
        entity_id=approval.id,
        before=before,
        after=cast("dict[str, object]", snapshot(approval)),
        actor=actor,
    )
    await session.flush()
    return approval


async def withdraw(session: AsyncSession, approval: Approval, actor: Principal) -> None:
    """Set aside one pending approval its negotiation moved past, recording who did.

    An edited target supersedes a pending ask (#799); a new accept request, an
    ask-again or a reclassified reply supersedes a pending accept (#785).
    """

    before = cast("dict[str, object]", snapshot(approval))
    approval.status = ApprovalStatus.CANCELLED.value
    approval.decided_by = actor.user_id
    approval.decided_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(approval)
    await audit(
        session,
        action="approval.withdrawn",
        entity_type="approval",
        entity_id=approval.id,
        before=before,
        after=cast("dict[str, object]", snapshot(approval)),
        actor=actor,
    )


async def cancel_pending(session: AsyncSession, negotiation: Negotiation, actor: Principal) -> None:
    """Cancel every undecided approval on a negotiation that is closing (#647)."""

    pending = (
        await session.scalars(
            select(Approval).where(
                Approval.tenant_id == negotiation.tenant_id,
                Approval.status == ApprovalStatus.PENDING.value,
                Approval.subject_type == "negotiation_message",
                Approval.subject_id.in_(
                    select(NegotiationMessage.id).where(
                        NegotiationMessage.negotiation_id == negotiation.id
                    )
                ),
            )
        )
    ).all()
    for approval in pending:
        before = cast("dict[str, object]", snapshot(approval))
        approval.status = ApprovalStatus.CANCELLED.value
        approval.decided_at = datetime.now(UTC)
        await session.flush()
        await session.refresh(approval)
        await audit(
            session,
            action="approval.cancelled",
            entity_type="approval",
            entity_id=approval.id,
            before=before,
            after=cast("dict[str, object]", snapshot(approval)),
            actor=actor,
        )


__all__ = [
    "ACCEPT_COUNTER",
    "AcceptRouting",
    "ApprovalAction",
    "Decision",
    "accept_routing",
    "action_of",
    "allowed_actions",
    "cancel_pending",
    "decide",
    "latest_for",
    "request",
    "request_accept",
    "subject_snapshot",
    "withdraw",
]
