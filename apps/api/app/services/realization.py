"""Realization matcher: the only module allowed to call ``mark_realized`` (#265).

A later invoice or PO at (or under) the agreed price is the sole proof a
savings event is real. ``match`` finds the open agreed event one normalized
observation could prove; ``apply`` decides, records the idempotency link, and
either realizes it or routes a higher price to review. Every call anywhere in
this module's call stack is what ``app.services.savings._assert_matcher_caller``
checks for -- this is the caller-boundary #264 built ahead of this issue.
"""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.models.evidence import EvidenceRole, EvidenceSourceType
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.realization_link import RealizationLink
from app.models.review import ReviewKind
from app.models.savings import SavingsEvent, SavingsStage
from app.rules.display import price
from app.services import savings as savings_service
from app.services.audit import Actor, audit
from app.services.review import route_to_review

__all__ = ["apply", "match"]

_MATCHABLE_SOURCE_TYPES = frozenset({SourceType.INVOICE.value, SourceType.PO.value})
_TOLERANCE = Decimal("1.005")


def _require_tenant() -> UUID:
    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("realization matching requires tenant context")
    return tenant_id


async def match(session: AsyncSession, observation: PriceObservation) -> SavingsEvent | None:
    """The open agreed savings event ``observation`` could realize, if any.

    Only a normalized, ``verified`` invoice or PO observation with a known
    quantity can match: an unresolved normalization or a ``probable``
    assumption-based price is exactly golden rule 6's "unresolved unit, pack,
    tax, currency or tier -- refuse to compare" (quotes and catalog rows never
    qualify at all, and neither does a line with no invoiced quantity).
    """

    unmatchable = (
        observation.source_type not in _MATCHABLE_SOURCE_TYPES
        or observation.normalization_status != NormalizationStatus.NORMALIZED.value
        or observation.confidence != "verified"
        or observation.normalized_unit_price is None
        or observation.quantity is None
        or observation.quantity <= 0
        or observation.canonical_item_id is None
    )
    if unmatchable:
        return None

    tenant_id = _require_tenant()
    candidate: SavingsEvent | None = await session.scalar(
        select(SavingsEvent)
        .where(
            SavingsEvent.tenant_id == tenant_id,
            SavingsEvent.supplier_id == observation.supplier_id,
            SavingsEvent.canonical_item_id == observation.canonical_item_id,
            SavingsEvent.status.in_((SavingsStage.AGREED.value, SavingsStage.REALIZED.value)),
            SavingsEvent.agreed_price.is_not(None),
            SavingsEvent.agreed_at.is_not(None),
            SavingsEvent.agreed_at < observation.observed_at,
        )
        .order_by(SavingsEvent.agreed_at)
        .limit(1)
    )
    return candidate


async def apply(
    session: AsyncSession,
    event: SavingsEvent,
    observation: PriceObservation,
    *,
    actor: Actor | None = None,
) -> SavingsEvent | None:
    """Realize ``event`` from ``observation``, or route it to review.

    Idempotent per observation via ``realization_link``'s unique constraint:
    a re-run over an already-linked observation is a no-op. A price above the
    0.5% tolerance never realizes -- it creates a review item instead, with
    both numbers, and the event is left untouched (a false saving is worse
    than a missed one).
    """

    tenant_id = _require_tenant()
    already_linked = await session.scalar(
        select(RealizationLink).where(
            RealizationLink.event_id == event.id,
            RealizationLink.observation_id == observation.id,
        )
    )
    if already_linked is not None:
        return None

    normalized_price = observation.normalized_unit_price
    agreed_price = event.agreed_price
    quantity = observation.quantity
    if normalized_price is None or agreed_price is None or quantity is None:
        raise RuntimeError("realization.apply requires a matched observation/event pair")

    tolerance_price = agreed_price * _TOLERANCE
    if normalized_price > tolerance_price:
        await route_to_review(
            session,
            kind=ReviewKind.OTHER.value,
            subject_type="savings_event",
            subject_id=event.id,
            # Per-unit prices carry more precision than a currency's minor
            # unit, so they are shown at the price scale (app/rules/display.py),
            # never money-rounded and never as a raw storage-scale Decimal (#620).
            reason=(
                f"agreed_price_not_honoured: agreed {price(agreed_price)}"
                f" observed {price(normalized_price)}"
            ),
            dedupe_key=f"realization:{event.id}:{observation.id}",
        )
        await audit(
            session,
            action="realization.review",
            entity_type="savings_event",
            entity_id=event.id,
            after={
                "observation_id": observation.id,
                "source_type": observation.source_type,
                "agreed_price": agreed_price,
                "observed_price": normalized_price,
            },
            actor=actor,
        )
        return None

    link = RealizationLink.new(
        tenant_id=tenant_id,
        event_id=event.id,
        observation_id=observation.id,
        source_type=observation.source_type,
    )
    session.add(link)
    await session.flush()

    # mark_realized's shared _transition helper already audits this stage
    # write (before/after snapshot, including the appended invoice_ids); no
    # second audit call for the same invocation.
    realized = await savings_service.mark_realized(
        session,
        event,
        realized_price=normalized_price,
        quantity=quantity,
        invoice_ids=[observation.source_id],
        actor=actor,
    )
    # The observation, not its invoice or PO line, is cited: it exists for both
    # sources, and it is the row the matcher actually compared (#610).
    await savings_service.cite(
        session,
        realized,
        role=EvidenceRole.REALIZATION,
        source_type=EvidenceSourceType.PRICE_OBSERVATION,
        source_id=observation.id,
        quoted_text=savings_service.observation_quote(observation),
        actor=actor,
    )
    return realized
