"""Deals in motion for Home (#774): every item and supplier pair where it stands.

Read only, built from the ledger rows each stage already owns:

- check: open pack, tax and item-match review items, the questions that block a comparison;
- find: open opportunities;
- negotiate and approve: negotiations by FSM state, with the pending approval when one waits;
- prove: agreed and realized savings events, and agreed prices a later invoice did not honour.

Prices and savings are copied from their rows; nothing here adds, subtracts or divides money.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.db.guard import current_tenant_id
from app.models.approval import Approval, ApprovalStatus
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.opportunity import Opportunity, OpportunityConfidence, OpportunityStatus
from app.models.price_observation import PriceObservation
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewAudience, ReviewItem, ReviewKind, ReviewStatus
from app.models.savings import SavingsEvent, SavingsStage
from app.models.supplier import Supplier
from app.schemas.home import DealAction, DealEvent, DealOut, DealStage, DealState
from app.services.approvals import allowed_actions
from app.services.negotiations import _latest_counter_price

__all__ = ["DEALS_LIMIT", "deals_in_motion"]

DEALS_LIMIT = 20

# An event fixes the stage it happens in, who moves it next and the button that does.
_EVENTS: dict[DealEvent, tuple[DealStage, DealState, DealAction]] = {
    "pack_unknown": ("check", "waiting_on_you", "answer_question"),
    "tax_unknown": ("check", "waiting_on_you", "answer_question"),
    "item_unmapped": ("check", "waiting_on_you", "answer_question"),
    "saving_found": ("find", "ready", "start_negotiation"),
    "ask_to_draft": ("negotiate", "waiting_on_you", "open_negotiation"),
    "drafting_ask": ("negotiate", "working", "open_negotiation"),
    "ask_drafted": ("negotiate", "waiting_on_you", "open_negotiation"),
    "decision_needed": ("approve", "waiting_on_you", "decide"),
    "waiting_for_approver": ("approve", "waiting_on_approver", "open_negotiation"),
    "ready_to_send": ("approve", "waiting_on_you", "open_negotiation"),
    "waiting_for_reply": ("negotiate", "waiting_on_supplier", "log_reply"),
    "supplier_replied": ("negotiate", "waiting_on_you", "answer_supplier"),
    "supplier_countered": ("negotiate", "waiting_on_you", "answer_supplier"),
    "supplier_accepted": ("negotiate", "waiting_on_you", "close_deal"),
    "supplier_declined": ("negotiate", "waiting_on_you", "answer_supplier"),
    "waiting_for_invoice": ("prove", "waiting_on_invoice", "add_invoice"),
    "price_not_honoured": ("prove", "issue", "review_issue"),
    "realized": ("prove", "done", "view_savings"),
}

# Most urgent first: needs you, then ready, APRON working, someone else, done.
_RANK: dict[DealState, int] = {
    "waiting_on_you": 0,
    "issue": 0,
    "ready": 1,
    "working": 2,
    "waiting_on_supplier": 3,
    "waiting_on_approver": 3,
    "waiting_on_invoice": 3,
    "done": 4,
}

_CHECK_EVENTS: dict[str, DealEvent] = {
    ReviewKind.PACK_UNRESOLVED.value: "pack_unknown",
    ReviewKind.TAX_UNRESOLVED.value: "tax_unknown",
    ReviewKind.ITEM_MATCH.value: "item_unmapped",
}

_NEGOTIATION_EVENTS: dict[str, DealEvent] = {
    NegotiationState.INITIATED.value: "ask_to_draft",
    NegotiationState.TARGET_SET.value: "ask_to_draft",
    NegotiationState.ASK_DRAFTED.value: "ask_drafted",
    NegotiationState.SENT.value: "waiting_for_reply",
    NegotiationState.SUPPLIER_RESPONSE.value: "supplier_replied",
    NegotiationState.COUNTER.value: "supplier_countered",
    NegotiationState.ACCEPT.value: "supplier_accepted",
    NegotiationState.REJECT.value: "supplier_declined",
}

# realization.apply's review reason prefix and dedupe key, ``realization:{event}:{observation}``.
_NOT_HONOURED = "agreed_price_not_honoured"


def _deal(event: DealEvent, key: str, since: datetime, **fields: object) -> DealOut:
    stage, state, action = _EVENTS[event]
    return DealOut.model_validate(
        {"key": key, "stage": stage, "state": state, "event": event, "action": action}
        | {"since": since, **fields}
    )


def _tenant() -> UUID:
    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("deals_in_motion requires tenant context")
    return tenant_id


async def _check_subject(
    session: AsyncSession, item: ReviewItem
) -> tuple[CanonicalItem | None, str | None, Supplier | None, ItemPack | None]:
    """The item, its name, the supplier and the pack a blocking review item is about."""

    canonical_id: UUID | None = None
    name: str | None = None
    supplier_id: UUID | None = None
    pack: ItemPack | None = None
    if item.subject_type in ("item", "canonical_item"):
        canonical_id = item.subject_id
    elif item.subject_type == "item_pack":
        pack = await session.get(ItemPack, item.subject_id)
        canonical_id = None if pack is None else pack.canonical_item_id
    elif item.subject_type == "catalog_item":
        catalog_item = await session.get(CatalogItem, item.subject_id)
        if catalog_item is not None:
            canonical_id, name = catalog_item.canonical_item_id, catalog_item.description
            supplier_id = catalog_item.supplier_id
    elif item.subject_type == "quote_line":
        line = await session.get(QuoteLine, item.subject_id)
        if line is not None:
            canonical_id, name = line.canonical_item_id, line.supplier_description
            quote = await session.get(SupplierQuote, line.supplier_quote_id)
            supplier_id = None if quote is None else quote.supplier_id
    canonical = None if canonical_id is None else await session.get(CanonicalItem, canonical_id)
    supplier = None if supplier_id is None else await session.get(Supplier, supplier_id)
    return canonical, canonical.name if canonical is not None else name, supplier, pack


async def _check(session: AsyncSession, tenant_id: UUID) -> list[DealOut]:
    items = (
        await session.scalars(
            select(ReviewItem)
            .where(
                ReviewItem.tenant_id == tenant_id,
                ReviewItem.status == ReviewStatus.OPEN.value,
                ReviewItem.audience == ReviewAudience.BUYER.value,
                ReviewItem.kind.in_(list(_CHECK_EVENTS)),
            )
            .order_by(ReviewItem.created_at, ReviewItem.id)
            .limit(DEALS_LIMIT)
        )
    ).all()
    deals = []
    for item in items:
        canonical, name, supplier, pack = await _check_subject(session, item)
        deals.append(
            _deal(
                _CHECK_EVENTS[item.kind],
                f"review:{item.id}",
                item.created_at,
                item_id=None if canonical is None else canonical.id,
                item_name=name,
                supplier_id=None if supplier is None else supplier.id,
                supplier_name=None if supplier is None else supplier.name,
                pack_name=None if pack is None else pack.pack_name,
                units_per_pack=None if pack is None else pack.units_per_pack,
                review_item_id=item.id,
            )
        )
    return deals


async def _find(session: AsyncSession, tenant_id: UUID) -> list[DealOut]:
    rows = (
        await session.execute(
            select(Opportunity, Supplier, CanonicalItem)
            .join(Supplier, Supplier.id == Opportunity.supplier_id)
            .outerjoin(CanonicalItem, CanonicalItem.id == Opportunity.canonical_item_id)
            .where(
                Opportunity.tenant_id == tenant_id,
                Opportunity.status == OpportunityStatus.OPEN.value,
            )
            .order_by(Opportunity.identified_savings.desc().nulls_last(), Opportunity.id)
            .limit(DEALS_LIMIT)
        )
    ).all()
    deals = []
    for opportunity, supplier, item in rows:
        confidence = OpportunityConfidence(opportunity.confidence)
        deals.append(
            _deal(
                "saving_found",
                f"opportunity:{opportunity.id}",
                opportunity.created_at,
                item_id=None if item is None else item.id,
                item_name=None if item is None else item.name,
                supplier_id=supplier.id,
                supplier_name=supplier.name,
                currency=opportunity.currency,
                confidence=confidence,
                # Golden rule 6: an unverified saving is never shown, whatever a row holds.
                identified_savings=(
                    None
                    if confidence is OpportunityConfidence.UNVERIFIED
                    else opportunity.identified_savings
                ),
                opportunity_id=opportunity.id,
            )
        )
    return deals


async def _pending_approvals(session: AsyncSession, tenant_id: UUID) -> dict[UUID, Approval]:
    """The newest pending approval per negotiation, whether it names the ask or the negotiation."""

    negotiation_id = func.coalesce(NegotiationMessage.negotiation_id, Approval.subject_id)
    rows = (
        await session.execute(
            select(Approval, negotiation_id)
            .outerjoin(
                NegotiationMessage,
                and_(
                    Approval.subject_type == "negotiation_message",
                    NegotiationMessage.id == Approval.subject_id,
                ),
            )
            .where(
                Approval.tenant_id == tenant_id,
                Approval.status == ApprovalStatus.PENDING.value,
                Approval.subject_type.in_(("negotiation_message", "negotiation")),
            )
            .order_by(Approval.created_at)
        )
    ).all()
    return {negotiation: approval for approval, negotiation in rows}


def _negotiation_event(
    negotiation: Negotiation, approval: Approval | None, principal: Principal
) -> DealEvent:
    if negotiation.state == NegotiationState.WAITING_APPROVAL.value:
        if approval is None:
            return "ready_to_send"
        return "decision_needed" if allowed_actions(approval, principal) else "waiting_for_approver"
    if negotiation.draft_requested_at is not None:
        return "drafting_ask"
    return _NEGOTIATION_EVENTS[negotiation.state]


async def _negotiations(
    session: AsyncSession, tenant_id: UUID, principal: Principal
) -> list[DealOut]:
    # ponytail: every open negotiation is loaded; they are the buyer's live work, so few.
    rows = (
        await session.execute(
            select(Negotiation, Supplier, CanonicalItem)
            .join(Supplier, Supplier.id == Negotiation.supplier_id)
            .join(CanonicalItem, CanonicalItem.id == Negotiation.canonical_item_id)
            .where(
                Negotiation.tenant_id == tenant_id,
                Negotiation.state != NegotiationState.CLOSED.value,
            )
        )
    ).all()
    approvals = await _pending_approvals(session, tenant_id)
    deals = []
    for negotiation, supplier, item in rows:
        # Only an ask waiting on approval carries one; any other stays in "Also needs you".
        waiting = negotiation.state == NegotiationState.WAITING_APPROVAL.value
        approval = approvals.get(negotiation.id) if waiting else None
        event = _negotiation_event(negotiation, approval, principal)
        target = approval.subject_snapshot.get("target_price") if approval is not None else None
        deals.append(
            _deal(
                event,
                f"negotiation:{negotiation.id}",
                approval.created_at if approval is not None else negotiation.updated_at,
                item_id=item.id,
                item_name=item.name,
                supplier_id=supplier.id,
                supplier_name=supplier.name,
                round=negotiation.round,
                currency=negotiation.currency,
                # The ask as requested (#633); the live target moves on a counter accept.
                target_price=negotiation.target_price if target is None else Decimal(str(target)),
                counter_price=(
                    _latest_counter_price(negotiation) if event == "supplier_countered" else None
                ),
                opportunity_id=negotiation.opportunity_id,
                negotiation_id=negotiation.id,
                approval_id=None if approval is None else approval.id,
            )
        )
    return deals


async def _not_honoured(session: AsyncSession, tenant_id: UUID) -> dict[UUID, ReviewItem]:
    """Open "agreed price not honoured" review items by savings event, newest last."""

    items = (
        await session.scalars(
            select(ReviewItem)
            .where(
                ReviewItem.tenant_id == tenant_id,
                ReviewItem.status == ReviewStatus.OPEN.value,
                ReviewItem.subject_type == "savings_event",
                ReviewItem.reason.startswith(_NOT_HONOURED),
            )
            .order_by(ReviewItem.created_at)
        )
    ).all()
    return {item.subject_id: item for item in items}


async def _invoiced_price(session: AsyncSession, item: ReviewItem) -> Decimal | None:
    """The observed price realization refused, from the observation its dedupe key names."""

    try:
        observation_id = UUID(item.dedupe_key.rsplit(":", 1)[-1])
    except ValueError:
        return None
    observation = await session.get(PriceObservation, observation_id)
    return None if observation is None else observation.normalized_unit_price


async def _prove(session: AsyncSession, tenant_id: UUID) -> list[DealOut]:
    issues = await _not_honoured(session, tenant_id)
    base = (
        select(SavingsEvent, Supplier, CanonicalItem)
        .join(Supplier, Supplier.id == SavingsEvent.supplier_id)
        .join(CanonicalItem, CanonicalItem.id == SavingsEvent.canonical_item_id)
        .where(SavingsEvent.tenant_id == tenant_id)
    )
    in_flight = (
        await session.execute(
            base.where(
                (SavingsEvent.status == SavingsStage.AGREED.value)
                | SavingsEvent.id.in_(list(issues))
            )
            .order_by(SavingsEvent.agreed_at)
            .limit(DEALS_LIMIT)
        )
    ).all()
    # Done ones are the most recent proofs only; the savings screen keeps the rest.
    realized = (
        await session.execute(
            base.where(
                SavingsEvent.status == SavingsStage.REALIZED.value,
                SavingsEvent.id.not_in(list(issues)),
            )
            .order_by(SavingsEvent.realized_at.desc())
            .limit(DEALS_LIMIT)
        )
    ).all()
    deals = []
    for event, supplier, item in [*in_flight, *realized]:
        issue = issues.get(event.id)
        common: dict[str, object] = {
            "item_id": item.id,
            "item_name": item.name,
            "supplier_id": supplier.id,
            "supplier_name": supplier.name,
            "currency": event.currency,
            "agreed_price": event.agreed_price,
            "opportunity_id": event.opportunity_id,
            "negotiation_id": event.negotiation_id,
        }
        key = f"savings:{event.id}"
        if issue is not None:
            invoiced = await _invoiced_price(session, issue)
            deals.append(
                _deal(
                    "price_not_honoured",
                    key,
                    issue.created_at,
                    invoiced_price=invoiced,
                    review_item_id=issue.id,
                    **common,
                )
            )
        elif event.status == SavingsStage.REALIZED.value and event.realized_at is not None:
            deals.append(
                _deal(
                    "realized",
                    key,
                    event.realized_at,
                    realized_savings=event.realized_savings,
                    invoice_count=len(event.invoice_ids),
                    **common,
                )
            )
        elif event.agreed_at is not None:
            deals.append(_deal("waiting_for_invoice", key, event.agreed_at, **common))
    return deals


def _urgency(deal: DealOut) -> tuple[int, float]:
    # Oldest first while it waits; newest first once it is done.
    stamp = deal.since.timestamp()
    return _RANK[deal.state], -stamp if deal.state == "done" else stamp


async def deals_in_motion(session: AsyncSession, principal: Principal) -> list[DealOut]:
    """The most urgent ``DEALS_LIMIT`` deals of the caller's tenant."""

    tenant_id = _tenant()
    deals = [
        *await _check(session, tenant_id),
        *await _find(session, tenant_id),
        *await _negotiations(session, tenant_id, principal),
        *await _prove(session, tenant_id),
    ]
    return sorted(deals, key=_urgency)[:DEALS_LIMIT]
