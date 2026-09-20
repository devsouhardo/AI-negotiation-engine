"""Invoice/PO to savings-event matcher -- the only caller of ``mark_realized``.

TODO(#265): build the real matcher: reconcile invoiced or PO'd quantities
against agreed savings events and call ``mark_realized`` with the proven
price and quantity, on whatever schedule or trigger #265 decides. Until then
this module exists only to hold the caller-module boundary that
``app.services.savings.mark_realized`` enforces (see
``test_realized_only_via_matcher_module``); it is not registered as a job.
"""

from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.savings import SavingsEvent
from app.services import savings as savings_service
from app.services.audit import Actor

__all__ = ["call_mark_realized"]


async def call_mark_realized(  # noqa: PLR0913 -- every keyword is a distinct realized-stage field
    session: AsyncSession,
    savings_event: SavingsEvent,
    *,
    realized_price: Decimal,
    quantity: Decimal,
    invoice_ids: list[UUID],
    actor: Actor | None = None,
) -> SavingsEvent:
    """TODO(#265): replace with real invoice/PO matching.

    Kept only so the caller-module boundary on ``mark_realized`` has one
    real, non-mocked module to prove itself against.
    """

    return await savings_service.mark_realized(
        session,
        savings_event,
        realized_price=realized_price,
        quantity=quantity,
        invoice_ids=invoice_ids,
        actor=actor,
    )
