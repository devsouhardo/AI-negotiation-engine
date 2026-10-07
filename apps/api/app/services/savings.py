"""Savings event stage transitions: identified, asked, agreed, realized, cancelled.

Every write to ``SavingsEvent.status`` goes through ``next_status`` in
``app.rules.savings_stage`` -- the only place a stage move is judged legal --
and every write is audited. ``mark_identified`` is the exception: it builds
the row at creation time, so there is no prior stage to check.

``mark_realized`` is callable only from ``app.services.realization`` (#265),
the invoice/PO matcher: the caller-module check below is the enforced
boundary, matching this issue's own ``test_realized_only_via_matcher_module``.
"""

import inspect
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.errors import Conflict, Forbidden
from app.models.evidence import EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.negotiation import Negotiation
from app.models.opportunity import Opportunity, OpportunityConfidence
from app.models.price_observation import PriceObservation
from app.models.savings import SavingsEvent, SavingsStage
from app.rules.savings import realized as realized_savings_of
from app.rules.savings_stage import Event as StageEvent
from app.rules.savings_stage import Illegal, Stage, next_status
from app.services import evidence as evidence_service
from app.services.audit import Actor, audit, snapshot

__all__ = [
    "cancel",
    "cite",
    "mark_agreed",
    "mark_asked",
    "mark_identified",
    "mark_realized",
    "observation_quote",
]

_MATCHER_MODULE = "app.services.realization"


def _require_tenant() -> UUID:
    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("savings stage transitions require tenant context")
    return tenant_id


async def _transition(  # noqa: PLR0913 -- every keyword is a distinct transition input
    session: AsyncSession,
    savings_event: SavingsEvent,
    event: StageEvent,
    *,
    action: str,
    actor: Actor | None,
    mutate: Callable[[SavingsEvent], None],
) -> SavingsEvent:
    """Apply one legal stage move: check, mutate, flush, audit."""

    current = Stage(savings_event.status)
    result = next_status(current, event)
    if isinstance(result, Illegal):
        raise Conflict(
            f"savings event {savings_event.id} cannot {event.value} from {current.value}",
            type="illegal_savings_transition",
            title="Illegal savings stage transition",
        )

    before = cast("dict[str, object]", snapshot(savings_event))
    mutate(savings_event)
    savings_event.status = result.value
    session.add(savings_event)
    await session.flush()
    await session.refresh(savings_event)
    await audit(
        session,
        action=action,
        entity_type="savings_event",
        entity_id=savings_event.id,
        before=before,
        after=cast("dict[str, object]", snapshot(savings_event)),
        actor=actor,
    )
    return savings_event


def observation_quote(observation: PriceObservation) -> str:
    """The observation's own price facts, copied verbatim, as evidence text."""

    quantity = "" if observation.quantity is None else f", qty {observation.quantity}"
    return (
        f"{observation.source_type} {observation.quoted_price} {observation.currency}"
        f" per {observation.quoted_unit}{quantity}, {observation.observed_at.date().isoformat()}"
    )


async def cite(  # noqa: PLR0913 -- every keyword is a distinct evidence field
    session: AsyncSession,
    savings_event: SavingsEvent,
    *,
    role: EvidenceRole,
    source_type: EvidenceSourceType,
    source_id: UUID,
    quoted_text: str,
    actor: Actor | None = None,
) -> None:
    """Write one evidence row for a savings event's stage and link it (#610)."""

    evidence = await evidence_service.create(
        session,
        source_type=source_type,
        source_id=source_id,
        quoted_text=quoted_text,
        actor=actor,
    )
    await evidence_service.link(
        session,
        subject_type=EvidenceSubjectType.SAVINGS_EVENT,
        subject_id=savings_event.id,
        evidence_id=evidence.id,
        role=role,
        actor=actor,
    )


async def mark_identified(
    session: AsyncSession, opportunity: Opportunity, *, actor: Actor | None = None
) -> SavingsEvent | None:
    """Create the identified-stage savings event for one opportunity.

    Verified and probable opportunities each get an event, with
    ``identified_savings`` copied from the opportunity once and never
    recomputed after. Unverified opportunities never carry a savings number
    (golden rule 6) and get no event at all.
    """

    if opportunity.confidence == OpportunityConfidence.UNVERIFIED.value:
        return None
    if opportunity.identified_savings is None:
        return None
    if opportunity.canonical_item_id is None or opportunity.baseline_observation_id is None:
        return None

    baseline_observation = await session.get(PriceObservation, opportunity.baseline_observation_id)
    if baseline_observation is None or baseline_observation.normalized_unit_price is None:
        return None

    savings_event = SavingsEvent.new(
        tenant_id=_require_tenant(),
        canonical_item_id=opportunity.canonical_item_id,
        supplier_id=opportunity.supplier_id,
        opportunity_id=opportunity.id,
        baseline_price=baseline_observation.normalized_unit_price,
        baseline_source=baseline_observation.source_type,
        baseline_observation_id=baseline_observation.id,
        baseline_date=baseline_observation.observed_at.date(),
        quantity=opportunity.annual_volume,
        currency=opportunity.currency,
        identified_savings=opportunity.identified_savings,
        identified_at=datetime.now(UTC),
        status=SavingsStage.IDENTIFIED,
        confidence=opportunity.confidence,
    )
    session.add(savings_event)
    await session.flush()
    await session.refresh(savings_event)
    await cite(
        session,
        savings_event,
        role=EvidenceRole.BASELINE,
        source_type=EvidenceSourceType.PRICE_OBSERVATION,
        source_id=baseline_observation.id,
        quoted_text=observation_quote(baseline_observation),
        actor=actor,
    )
    await audit(
        session,
        action="savings_event.mark_identified",
        entity_type="savings_event",
        entity_id=savings_event.id,
        after=cast("dict[str, object]", snapshot(savings_event)),
        actor=actor,
    )
    return savings_event


async def mark_asked(
    session: AsyncSession, negotiation: Negotiation, *, actor: Actor | None = None
) -> SavingsEvent:
    """Move a negotiation's savings event to asked when its ask is sent.

    TODO(#256): call this from the mailto mark-sent path once it exists.
    """

    savings_event = await session.scalar(
        select(SavingsEvent).where(
            SavingsEvent.tenant_id == negotiation.tenant_id,
            SavingsEvent.negotiation_id == negotiation.id,
        )
    )
    if savings_event is None:
        raise Conflict(
            f"Negotiation {negotiation.id} has no savings event",
            type="savings_event_missing",
            title="Savings event is required",
        )

    def _apply(event: SavingsEvent) -> None:
        event.asked_at = datetime.now(UTC)

    return await _transition(
        session,
        savings_event,
        StageEvent.ASK,
        action="savings_event.mark_asked",
        actor=actor,
        mutate=_apply,
    )


async def mark_agreed(  # noqa: PLR0913 -- every keyword is a distinct agreed-stage field
    session: AsyncSession,
    savings_event: SavingsEvent,
    *,
    agreed_price: Decimal,
    agreed_savings: Decimal,
    evidence_ids: list[UUID],
    approval_id: UUID | None,
    actor: Actor | None = None,
) -> SavingsEvent:
    """Set the agreed-stage fields on one savings event and flush them."""

    def _apply(event: SavingsEvent) -> None:
        event.agreed_price = agreed_price
        event.agreed_savings = agreed_savings
        event.agreed_at = datetime.now(UTC)
        event.evidence_ids = [*event.evidence_ids, *evidence_ids]
        event.approval_id = approval_id

    return await _transition(
        session,
        savings_event,
        StageEvent.AGREE,
        action="savings_event.mark_agreed",
        actor=actor,
        mutate=_apply,
    )


def _assert_matcher_caller() -> None:
    """Only a call that passes through ``app.services.realization`` (#265) may reach here.

    Scans the whole call stack rather than a fixed frame depth: the matcher
    job is free to call ``mark_realized`` through its own helpers without
    silently defeating this boundary the moment it adds one.
    """

    in_matcher = any(
        frame.frame.f_globals.get("__name__", "") == _MATCHER_MODULE
        for frame in inspect.stack()[1:]
    )
    if not in_matcher:
        raise Forbidden(
            "mark_realized is callable only from the invoice/PO matcher module",
            type="realized_requires_matcher_module",
            title="Realized requires the matcher module",
        )


async def mark_realized(  # noqa: PLR0913 -- every keyword is a distinct realized-stage field
    session: AsyncSession,
    savings_event: SavingsEvent,
    *,
    realized_price: Decimal,
    quantity: Decimal,
    invoice_ids: list[UUID],
    actor: Actor | None = None,
) -> SavingsEvent:
    """Accumulate realized savings from one more proven invoice or PO.

    Repeat calls stay in the realized stage and add to ``realized_savings``
    rather than replacing it -- a savings event can be proven true by more
    than one invoice over time.
    """

    _assert_matcher_caller()

    delta = realized_savings_of(
        savings_event.baseline_price, realized_price, quantity, savings_event.currency
    )

    def _apply(event: SavingsEvent) -> None:
        event.realized_price = realized_price
        event.realized_savings = (event.realized_savings or Decimal(0)) + delta
        event.realized_at = datetime.now(UTC)
        event.invoice_ids = [*event.invoice_ids, *invoice_ids]

    return await _transition(
        session,
        savings_event,
        StageEvent.REALIZE,
        action="savings_event.mark_realized",
        actor=actor,
        mutate=_apply,
    )


async def cancel(
    session: AsyncSession, savings_event: SavingsEvent, reason: str, *, actor: Actor | None = None
) -> SavingsEvent:
    """Cancel a savings event from any stage but realized."""

    current = Stage(savings_event.status)
    result = next_status(current, StageEvent.CANCEL)
    if isinstance(result, Illegal):
        raise Conflict(
            f"savings event {savings_event.id} cannot cancel from {current.value}",
            type="illegal_savings_transition",
            title="Illegal savings stage transition",
        )

    before = cast("dict[str, object]", snapshot(savings_event))
    savings_event.status = result.value
    session.add(savings_event)
    await session.flush()
    await session.refresh(savings_event)
    after = cast("dict[str, object]", snapshot(savings_event))
    after["reason"] = reason
    await audit(
        session,
        action="savings_event.cancel",
        entity_type="savings_event",
        entity_id=savings_event.id,
        before=before,
        after=after,
        actor=actor,
    )
    return savings_event
