"""Negotiation lifecycle endpoints that are not part of the FSM itself."""

from datetime import date, datetime
from decimal import ROUND_CEILING, Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require
from app.auth.permissions import Permission
from app.auth.principal import Principal, current_principal
from app.db.guard import current_tenant_id
from app.db.tenant import tenant_session
from app.errors import Conflict, NotFound, problem_response
from app.logging import request_id_var
from app.models.approval import Approval
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.negotiation_policy import NegotiationPolicy
from app.models.opportunity import Opportunity
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.routers.approvals import serialize_approval
from app.rules.display import price_value
from app.schemas.approval import ApprovalOut
from app.schemas.base import DisplayPrice, Numeric18_6
from app.services import approvals as approvals_service
from app.services import autonomy as autonomy_service
from app.services import drafts as drafts_service
from app.services import negotiations as negotiations_service
from app.services.policy import get_or_create_policy
from app.tools import send as send_tool

router = APIRouter(tags=["negotiations"])


class DraftEditRequest(BaseModel):
    """The buyer's own edit to a drafted ask's body, with an optional claim baseline."""

    model_config = ConfigDict(extra="forbid")

    body: str
    claims: list[dict[str, object]] | None = None


class TargetRequest(BaseModel):
    """Target and walk-away prices for one negotiation round."""

    model_config = ConfigDict(extra="forbid")

    target_price: Numeric18_6
    walk_away_price: Numeric18_6


class NegotiationMessageOut(BaseModel):
    """Message and firewall facts needed by the negotiation workspace."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    round: int
    direction: str
    status: str
    body: str
    claims: list[object]
    firewall_result: dict[str, object] | None
    message_id: str | None
    in_reply_to: str | None
    sent_at: datetime | None
    classification: dict[str, object] | None


class NegotiationPolicySummary(BaseModel):
    """Policy limits plus the deterministic floor for this quote."""

    model_config = ConfigDict(extra="forbid")

    max_concession_pct: Decimal
    min_supplier_score: int
    payment_terms_max_days: int
    policy_floor: Decimal | None


class NegotiationOut(BaseModel):
    """Compact negotiation row returned by create, list, and target routes."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    tenant_id: UUID
    opportunity_id: UUID | None
    supplier_id: UUID
    supplier_name: str | None = None
    canonical_item_id: UUID
    item_name: str | None = None
    owner_user_id: UUID
    owner_name: str | None = None
    state: str
    round: int
    target_price: Decimal | None
    walk_away_price: Decimal | None
    reference_price: DisplayPrice | None
    baseline_price: DisplayPrice | None
    currency: str
    risk_tier: str | None
    closed_outcome: str | None
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    # The draft_ask job is writing the next ask (#754); poll until false.
    drafting: bool = False
    # Why the last requested draft could not be written, until the next request.
    draft_error: str | None = None
    # The day an accepted counter's price takes effect, once its accept is approved (#785).
    agreed_from: date | None = None


class ReassessmentOut(BaseModel):
    """A deterministic counter recommendation and resulting negotiation facts."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["accept", "ask_again", "escalate"]
    proposed_target: Decimal | None
    reasons: list[str]
    state: str
    round: int
    target_price: Decimal | None
    walk_away_price: Decimal | None
    auto_drafted: bool = False


class AcceptCounterRequest(BaseModel):
    """The day the counter's price starts; omitted, the supplier's stated date or today."""

    model_config = ConfigDict(extra="forbid")

    agreed_from: date | None = None


class AcceptCounterOut(NegotiationOut):
    """Negotiation state plus the approval accepting the counter waits on (#785)."""

    counter_message_id: UUID
    approval: ApprovalOut


class ReclassifyRequest(BaseModel):
    """How the buyer reads a reply APRON took for a counter ("Not a counter?", #785)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["accept", "counter", "reject"]
    # Required for a counter; the service refuses one without it (after the tenant 404).
    counter_price: Numeric18_6 | None = Field(default=None, gt=0)


class CounterOut(BaseModel):
    """The supplier's counter as the workspace states it; the browser computes none of it."""

    model_config = ConfigDict(extra="forbid")

    message_id: UUID
    price: Decimal
    # Signed percent of the target, one place: 1.5 reads "1.5% above your target".
    pct_from_target: Decimal | None
    # Policy sends accepting it to a person ("needs approval") rather than auto.
    accept_needs_approval: bool
    agreed_from_default: date


class CloseRequest(BaseModel):
    """Outcome and evidence for closing one negotiation."""

    model_config = ConfigDict(extra="forbid")

    outcome: Literal["won", "lost"]
    agreed_price: Numeric18_6 | None = None
    confirmation_message_id: UUID | None = None
    manual_evidence_document_id: UUID | None = None
    note: str | None = None


class CloseNegotiationOut(NegotiationOut):
    """Negotiation state plus the savings event fields the close call set."""

    savings_event_id: UUID
    savings_status: str
    agreed_price: Decimal | None
    agreed_savings: Decimal | None
    evidence_ids: list[UUID]
    approval_id: UUID | None


class SendOut(BaseModel):
    """The typed send tool's own result: a mailto: handoff for the buyer."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["mailto"]
    mailto: str


class MarkSentRequest(BaseModel):
    """The buyer's own confirmation that they sent the mailto: draft."""

    model_config = ConfigDict(extra="forbid")

    external_message_id: str | None = None


class MarkSentOut(NegotiationOut):
    """Negotiation state plus the message the buyer just confirmed sending."""

    message_id: UUID
    message_status: str
    sent_at: datetime | None


class NegotiationPage(BaseModel):
    """Paginated negotiation rows."""

    model_config = ConfigDict(extra="forbid")

    items: list[NegotiationOut]
    total: int
    limit: int
    offset: int


class NegotiationDetailOut(NegotiationOut):
    """A negotiation workspace payload."""

    messages: list[NegotiationMessageOut]
    approvals: list[ApprovalOut]
    policy_floor: Decimal | None
    policy_summary: NegotiationPolicySummary
    evidence_exclusions_count: int
    # The ask's subject line, built by the send tool, shown beside To and the body (#785).
    email_subject: str
    # The counter while the negotiation is in COUNTER, else null.
    counter: CounterOut | None


async def _negotiation_or_404(session: AsyncSession, negotiation_id: UUID) -> Negotiation:
    negotiation = await session.scalar(
        select(Negotiation).where(
            Negotiation.id == negotiation_id,
            Negotiation.tenant_id == current_tenant_id.get(),
        )
    )
    if negotiation is None:
        raise NotFound(f"Negotiation {negotiation_id} was not found")
    return negotiation


async def _opportunity_or_404(session: AsyncSession, opportunity_id: UUID) -> Opportunity:
    opportunity = await session.scalar(
        select(Opportunity).where(
            Opportunity.id == opportunity_id,
            Opportunity.tenant_id == current_tenant_id.get(),
        )
    )
    if opportunity is None:
        raise NotFound(f"Opportunity {opportunity_id} was not found")
    return opportunity


def _current_draft_message(negotiation: Negotiation) -> NegotiationMessage:
    """The latest outbound message in the current round still awaiting submit."""

    candidates = [
        message
        for message in negotiation.messages
        if message.direction == "out"
        and message.round == negotiation.round
        and message.status in ("draft", "blocked")
    ]
    if not candidates:
        raise Conflict(
            f"Negotiation {negotiation.id} has no drafted ask to submit",
            type="no_draft_message",
            title="No draft to submit",
        )
    return candidates[-1]


def _current_out_message(negotiation: Negotiation) -> NegotiationMessage:
    """The current round's outbound message, whatever its status.

    The send tool itself decides sendability (firewall, approval, state,
    autonomy level); the router only has to find the right message to hand
    it, including for a negotiation that is not actually ready to send.
    """

    candidates = [
        message
        for message in negotiation.messages
        if message.direction == "out" and message.round == negotiation.round
    ]
    if not candidates:
        raise Conflict(
            f"Negotiation {negotiation.id} has no message to send",
            type="no_message_to_send",
            title="No message to send",
        )
    return candidates[-1]


def _policy_floor(reference_price: Decimal | None, policy: NegotiationPolicy) -> Decimal | None:
    if reference_price is None:
        return None
    floor = reference_price * (Decimal("100") - policy.max_concession_pct) / Decimal("100")
    return price_value(floor, rounding=ROUND_CEILING)


def _row_out(
    negotiation: Negotiation,
    supplier: Supplier | None,
    item: CanonicalItem | None,
    owner: AppUser | None,
) -> NegotiationOut:
    return NegotiationOut(
        id=negotiation.id,
        tenant_id=negotiation.tenant_id,
        opportunity_id=negotiation.opportunity_id,
        supplier_id=negotiation.supplier_id,
        supplier_name=None if supplier is None else supplier.name,
        canonical_item_id=negotiation.canonical_item_id,
        item_name=None if item is None else item.name,
        owner_user_id=negotiation.owner_user_id,
        owner_name=None if owner is None else owner.name,
        state=negotiation.state,
        round=negotiation.round,
        target_price=negotiation.target_price,
        walk_away_price=negotiation.walk_away_price,
        reference_price=negotiation.reference_price,
        baseline_price=negotiation.baseline_price,
        currency=negotiation.currency,
        risk_tier=negotiation.risk_tier,
        closed_outcome=negotiation.closed_outcome,
        closed_at=negotiation.closed_at,
        created_at=negotiation.created_at,
        updated_at=negotiation.updated_at,
        drafting=negotiations_service.is_drafting(negotiation),
        draft_error=negotiation.draft_error,
        agreed_from=negotiation.agreed_from,
    )


def _excluded_claim_count(message: NegotiationMessage) -> int:
    if message.firewall_result is None:
        return 0
    raw_claims = message.firewall_result.get("claims", [])
    if not isinstance(raw_claims, list):
        return 0
    return sum(
        1 for claim in raw_claims if isinstance(claim, dict) and claim.get("status") == "excluded"
    )


@router.post(
    "/opportunities/{opportunity_id}/negotiate",
    response_model=NegotiationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_negotiation(
    opportunity_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> NegotiationOut:
    """Create a negotiation only from an open, verified opportunity."""

    opportunity = await _opportunity_or_404(session, opportunity_id)
    negotiation = await negotiations_service.create_from_opportunity(
        session, opportunity, principal
    )
    supplier = await session.get(Supplier, negotiation.supplier_id)
    item = await session.get(CanonicalItem, negotiation.canonical_item_id)
    owner = await session.get(AppUser, negotiation.owner_user_id)
    return _row_out(negotiation, supplier, item, owner)


@router.post("/negotiations/{negotiation_id}/target", response_model=NegotiationOut)
async def set_negotiation_target(
    negotiation_id: UUID,
    payload: TargetRequest,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> NegotiationOut:
    """Validate target and walk-away against ordering and tenant policy.

    From ``WAITING_APPROVAL`` this is Edit target (#799): the pending approval is
    withdrawn and the negotiation goes back to the target step to draft again.
    """

    negotiation = await _negotiation_or_404(session, negotiation_id)
    apply = (
        negotiations_service.edit_target
        if negotiation.state == NegotiationState.WAITING_APPROVAL.value
        else negotiations_service.set_target
    )
    updated = await apply(
        session,
        negotiation,
        payload.target_price,
        payload.walk_away_price,
        principal,
    )
    supplier = await session.get(Supplier, updated.supplier_id)
    item = await session.get(CanonicalItem, updated.canonical_item_id)
    owner = await session.get(AppUser, updated.owner_user_id)
    return _row_out(updated, supplier, item, owner)


def _message_out(message: NegotiationMessage) -> NegotiationMessageOut:
    return NegotiationMessageOut(
        id=message.id,
        round=message.round,
        direction=message.direction,
        status=message.status,
        body=message.body,
        claims=message.claims,
        firewall_result=message.firewall_result,
        message_id=message.message_id,
        in_reply_to=message.in_reply_to,
        sent_at=message.sent_at,
        classification=message.classification,
    )


async def _draft_names(
    session: AsyncSession, principal: Principal, negotiation: Negotiation
) -> tuple[str, str]:
    """The buyer and tenant names a draft signs off with."""

    user = await session.get(AppUser, principal.user_id)
    tenant = await session.get(Tenant, negotiation.tenant_id)
    buyer_name = (
        (user.name if user is not None else None)
        or (user.email if user is not None else None)
        or "Buyer"
    )
    return buyer_name, tenant.name if tenant is not None else ""


@router.post("/negotiations/{negotiation_id}/draft", response_model=NegotiationOut, status_code=202)
async def draft_negotiation_ask(
    negotiation_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> NegotiationOut:
    """Queue the next ask's draft and answer at once (#754).

    The draft_ask job writes it; poll ``GET /negotiations/{id}`` until ``drafting``
    is false, then read the new message or ``draft_error``. A blocked draft still
    transitions and awaits a redraft.
    """

    negotiation = await _negotiation_or_404(session, negotiation_id)
    buyer_name, tenant_name = await _draft_names(session, principal, negotiation)
    updated = await negotiations_service.request_draft(
        session,
        negotiation,
        principal,
        buyer_name=buyer_name,
        tenant_name=tenant_name,
    )
    supplier = await session.get(Supplier, updated.supplier_id)
    item = await session.get(CanonicalItem, updated.canonical_item_id)
    owner = await session.get(AppUser, updated.owner_user_id)
    return _row_out(updated, supplier, item, owner)


@router.put("/negotiations/{negotiation_id}/draft", response_model=NegotiationMessageOut)
async def edit_negotiation_draft(
    negotiation_id: UUID,
    payload: DraftEditRequest,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> NegotiationMessageOut:
    """Apply the buyer's own edit to the current draft; a block still returns 200."""

    negotiation = await _negotiation_or_404(session, negotiation_id)
    message = _current_draft_message(negotiation)
    updated = await drafts_service.apply_edit(
        session, message, payload.body, payload.claims, principal
    )
    return _message_out(updated)


@router.post("/negotiations/{negotiation_id}/draft/recheck", response_model=NegotiationMessageOut)
async def recheck_negotiation_draft(
    negotiation_id: UUID,
    _: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> NegotiationMessageOut:
    """Re-run the firewall on the current draft without changing its body."""

    negotiation = await _negotiation_or_404(session, negotiation_id)
    message = _current_draft_message(negotiation)
    updated = await drafts_service.recheck(session, message)
    return _message_out(updated)


@router.post("/negotiations/{negotiation_id}/reassess", response_model=ReassessmentOut)
async def reassess_negotiation(
    negotiation_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ReassessmentOut:
    """Recommend the next action after a counter; only a new ask starts a round.

    At autonomy level 3 (gates passed) an ask-again also queues that next
    round's draft straight away; below it the buyer drafts it themselves.
    """

    negotiation = await _negotiation_or_404(session, negotiation_id)
    updated, recommendation = await negotiations_service.reassess_counter(
        session, negotiation, principal
    )
    auto_drafted = False
    if recommendation.action == "ask_again" and await autonomy_service.is_allowed(
        session, updated.tenant_id, "auto_draft_next_round"
    ):
        buyer_name, tenant_name = await _draft_names(session, principal, updated)
        updated = await negotiations_service.request_draft(
            session,
            updated,
            principal,
            buyer_name=buyer_name,
            tenant_name=tenant_name,
        )
        auto_drafted = True
    return ReassessmentOut(
        action=recommendation.action,
        proposed_target=recommendation.proposed_target,
        reasons=list(recommendation.reasons),
        state=updated.state,
        round=updated.round,
        target_price=updated.target_price,
        walk_away_price=updated.walk_away_price,
        auto_drafted=auto_drafted,
    )


@router.post(
    "/negotiations/{negotiation_id}/accept-counter",
    response_model=AcceptCounterOut,
)
async def accept_negotiation_counter(
    negotiation_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    payload: AcceptCounterRequest | None = None,
) -> AcceptCounterOut:
    """Ask to accept the latest counter; it is agreed only once its approval is (#785).

    Routed by the same risk tiers as an ask. Asking again with another
    ``agreed_from`` while one is pending withdraws that one and asks anew.
    """

    negotiation = await _negotiation_or_404(session, negotiation_id)
    updated, message, approval = await negotiations_service.accept_counter(
        session,
        negotiation,
        principal,
        agreed_from=None if payload is None else payload.agreed_from,
    )
    supplier = await session.get(Supplier, updated.supplier_id)
    item = await session.get(CanonicalItem, updated.canonical_item_id)
    owner = await session.get(AppUser, updated.owner_user_id)
    return AcceptCounterOut(
        **_row_out(updated, supplier, item, owner).model_dump(),
        counter_message_id=message.id,
        approval=await serialize_approval(session, approval, principal),
    )


@router.post("/negotiations/{negotiation_id}/reclassify", response_model=NegotiationOut)
async def reclassify_negotiation_reply(
    negotiation_id: UUID,
    payload: ReclassifyRequest,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> NegotiationOut:
    """Read a reply APRON took for a counter as the buyer says it is ("Not a counter?").

    Allowed while the negotiation is in ``COUNTER``; a pending accept of the old
    reading is withdrawn and the reply moves on as the new kind, all audited.
    """

    negotiation = await _negotiation_or_404(session, negotiation_id)
    updated, _ = await negotiations_service.reclassify_counter(
        session,
        negotiation,
        kind=payload.kind,
        counter_price=payload.counter_price,
        actor=principal,
    )
    supplier = await session.get(Supplier, updated.supplier_id)
    item = await session.get(CanonicalItem, updated.canonical_item_id)
    owner = await session.get(AppUser, updated.owner_user_id)
    return _row_out(updated, supplier, item, owner)


@router.post("/negotiations/{negotiation_id}/close", response_model=CloseNegotiationOut)
async def close_negotiation(
    negotiation_id: UUID,
    payload: CloseRequest,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> CloseNegotiationOut:
    """Close a negotiation won or lost, recording the agreed savings when won."""

    negotiation = await _negotiation_or_404(session, negotiation_id)
    updated, savings_event = await negotiations_service.close(
        session,
        negotiation,
        outcome=payload.outcome,
        agreed_price=payload.agreed_price,
        confirmation_message_id=payload.confirmation_message_id,
        manual_evidence_document_id=payload.manual_evidence_document_id,
        note=payload.note,
        actor=principal,
    )
    supplier = await session.get(Supplier, updated.supplier_id)
    item = await session.get(CanonicalItem, updated.canonical_item_id)
    owner = await session.get(AppUser, updated.owner_user_id)
    return CloseNegotiationOut(
        **_row_out(updated, supplier, item, owner).model_dump(),
        savings_event_id=savings_event.id,
        savings_status=savings_event.status,
        agreed_price=savings_event.agreed_price,
        agreed_savings=savings_event.agreed_savings,
        evidence_ids=savings_event.evidence_ids,
        approval_id=savings_event.approval_id,
    )


@router.get("/negotiations", response_model=NegotiationPage)
async def list_negotiations(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> NegotiationPage:
    """List this tenant's negotiations for the workspace table."""

    tenant_id = current_tenant_id.get()
    total = int(
        await session.scalar(
            select(func.count()).select_from(Negotiation).where(Negotiation.tenant_id == tenant_id)
        )
        or 0
    )
    rows = (
        await session.execute(
            select(Negotiation, Supplier, CanonicalItem, AppUser)
            .join(Supplier, Supplier.id == Negotiation.supplier_id)
            .join(CanonicalItem, CanonicalItem.id == Negotiation.canonical_item_id)
            .join(AppUser, AppUser.id == Negotiation.owner_user_id)
            .where(Negotiation.tenant_id == tenant_id)
            .order_by(Negotiation.created_at.desc(), Negotiation.id.desc())
        )
    ).all()
    return NegotiationPage(
        items=[
            _row_out(negotiation, supplier, item, owner)
            for negotiation, supplier, item, owner in rows
        ],
        total=total,
        limit=total,
        offset=0,
    )


@router.get("/negotiations/{negotiation_id}", response_model=NegotiationDetailOut)
async def get_negotiation(
    negotiation_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> NegotiationDetailOut:
    """Return messages, approvals, policy summary, and firewall exclusions."""

    negotiation = await _negotiation_or_404(session, negotiation_id)
    supplier = await session.get(Supplier, negotiation.supplier_id)
    item = await session.get(CanonicalItem, negotiation.canonical_item_id)
    owner = await session.get(AppUser, negotiation.owner_user_id)
    policy = await get_or_create_policy(session, negotiation.tenant_id)
    messages = [_message_out(message) for message in negotiation.messages]
    message_ids = [message.id for message in negotiation.messages]
    approval_filters = [Approval.subject_id == negotiation.id]
    if message_ids:
        approval_filters.append(Approval.subject_id.in_(message_ids))
    approvals = (
        await session.scalars(
            select(Approval)
            .where(
                Approval.tenant_id == negotiation.tenant_id,
                or_(*approval_filters),
            )
            .order_by(Approval.created_at.asc(), Approval.id.asc())
        )
    ).all()
    serialized_approvals = [
        await serialize_approval(session, approval, principal) for approval in approvals
    ]
    exclusions = sum(_excluded_claim_count(message) for message in negotiation.messages)
    floor = _policy_floor(negotiation.reference_price, policy)
    counter = None
    if negotiation.state == NegotiationState.COUNTER.value:
        try:
            facts = await negotiations_service.counter_facts(session, negotiation)
        except Conflict:
            facts = None  # no usable counter price: the reply panel shows the supplier's words
        if facts is not None:
            counter = CounterOut(
                message_id=facts.message.id,
                price=facts.price,
                pct_from_target=facts.pct_from_target,
                accept_needs_approval=facts.accept_needs_approval,
                agreed_from_default=facts.agreed_from_default,
            )
    return NegotiationDetailOut(
        **_row_out(negotiation, supplier, item, owner).model_dump(),
        messages=messages,
        approvals=serialized_approvals,
        policy_floor=floor,
        policy_summary=NegotiationPolicySummary(
            max_concession_pct=policy.max_concession_pct,
            min_supplier_score=policy.min_supplier_score,
            payment_terms_max_days=policy.payment_terms_max_days,
            policy_floor=floor,
        ),
        evidence_exclusions_count=exclusions,
        email_subject=send_tool.email_subject(negotiation),
        counter=counter,
    )


@router.post("/negotiations/{negotiation_id}/submit", response_model=ApprovalOut)
async def submit_negotiation(
    negotiation_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ApprovalOut:
    """Submit the current draft ask: compute risk and policy, then route its approval.

    The firewall is always rechecked here first (#254): a draft's stored
    ``firewall_result`` can go stale between drafting and submit (evidence
    removed, a supplier's do-not-cite flag flipped), and no submit path may
    trust a result it did not just recompute.
    """

    negotiation = await _negotiation_or_404(session, negotiation_id)
    message = _current_draft_message(negotiation)
    message = await drafts_service.recheck(session, message)
    if message.firewall_result is None or message.firewall_result.get("ok") is not True:
        claims = (message.firewall_result or {}).get("claims", [])
        raise Conflict(
            "Draft is blocked by the evidence firewall",
            type="draft_blocked",
            title="Draft is blocked",
            extensions={"claims": claims},
        )
    approval = await approvals_service.request(session, message, principal)
    return await serialize_approval(session, approval, principal)


@router.post("/negotiations/{negotiation_id}/send", response_model=SendOut)
async def send_negotiation_message(
    negotiation_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> SendOut | JSONResponse:
    """Hand back the buyer's mailto: draft for the current round's ask."""

    negotiation = await _negotiation_or_404(session, negotiation_id)
    message = _current_out_message(negotiation)
    try:
        result = await send_tool.send_supplier_message(session, message.id, principal)
    except Conflict as refusal:
        # Answered, not raised: a raised error rolls the request's transaction
        # back, and the refusal's audit row with it.
        return problem_response(refusal.problem(instance=request_id_var.get()))
    return SendOut(mode=result.mode, mailto=result.mailto)


@router.post("/negotiations/{negotiation_id}/mark-sent", response_model=MarkSentOut)
async def mark_negotiation_sent(
    negotiation_id: UUID,
    payload: MarkSentRequest,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> MarkSentOut:
    """Record the buyer's own confirmation that the mailto: draft was sent."""

    negotiation = await _negotiation_or_404(session, negotiation_id)
    updated, message = await send_tool.mark_sent(
        session, negotiation, principal, external_message_id=payload.external_message_id
    )
    supplier = await session.get(Supplier, updated.supplier_id)
    item = await session.get(CanonicalItem, updated.canonical_item_id)
    owner = await session.get(AppUser, updated.owner_user_id)
    return MarkSentOut(
        **_row_out(updated, supplier, item, owner).model_dump(),
        message_id=message.id,
        message_status=message.status,
        sent_at=message.sent_at,
    )


__all__ = ["router"]
