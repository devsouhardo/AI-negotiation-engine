"""Savings event stage transitions.

Only ``mark_agreed`` exists here: this issue (#259) writes the agreed stage
when a negotiation closes won. #264 owns the module and adds the other three
stage transitions (asked, realized, cancelled); keep this minimal until then.
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.savings import SavingsEvent, SavingsStage

__all__ = ["mark_agreed"]


async def mark_agreed(  # noqa: PLR0913 -- every keyword is a distinct agreed-stage field
    session: AsyncSession,
    savings_event: SavingsEvent,
    *,
    agreed_price: Decimal,
    agreed_savings: Decimal,
    evidence_ids: list[UUID],
    approval_id: UUID | None,
) -> SavingsEvent:
    """Set the agreed-stage fields on one savings event and flush them."""

    savings_event.agreed_price = agreed_price
    savings_event.agreed_savings = agreed_savings
    savings_event.agreed_at = datetime.now(UTC)
    savings_event.evidence_ids = [*savings_event.evidence_ids, *evidence_ids]
    savings_event.approval_id = approval_id
    savings_event.status = SavingsStage.AGREED.value
    session.add(savings_event)
    await session.flush()
    return savings_event
