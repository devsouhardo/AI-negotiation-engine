"""Read-only checks the negotiation FSM consults before a guarded transition.

``Guards`` is the interface `app.services.negotiation_fsm` calls; the rows it
reads (firewall results on #254, approval decisions on #255, send records on
#256) are filled in by later issues. This issue only defines how the FSM asks
the question and gives a default implementation that reads what already
exists on ``NegotiationMessage`` and ``Approval`` today.
"""

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import Conflict
from app.models.approval import Approval, ApprovalStatus
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.opportunity import Opportunity

_DECIDED_STATUSES = (ApprovalStatus.APPROVED.value, ApprovalStatus.AUTO.value)


class Guards(Protocol):
    """Checks the FSM must pass before it allows a guarded transition."""

    async def firewall_ok(self, message: NegotiationMessage) -> bool: ...

    async def approval_decided(self, message: NegotiationMessage) -> bool: ...

    async def send_recorded(self, message: NegotiationMessage) -> bool: ...


class DefaultGuards:
    """Reads the negotiation message and approval rows for the current tenant."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def firewall_ok(self, message: NegotiationMessage) -> bool:
        result = message.firewall_result
        return result is not None and result.get("ok") is True

    async def approval_decided(self, message: NegotiationMessage) -> bool:
        # The latest request decides: a message can carry a rejected or withdrawn
        # approval before the one that was approved (#785).
        approval = await self._session.scalar(
            select(Approval)
            .where(
                Approval.subject_type == "negotiation_message",
                Approval.subject_id == message.id,
            )
            .order_by(Approval.created_at.desc(), Approval.id.desc())
            .limit(1)
        )
        return approval is not None and approval.status in _DECIDED_STATUSES

    async def send_recorded(self, message: NegotiationMessage) -> bool:
        return message.status == "sent" and message.sent_at is not None


async def raise_if_baseline_changed(session: AsyncSession, negotiation: Negotiation) -> None:
    """409 while the source opportunity's baseline change is unacknowledged (#623)."""

    if negotiation.opportunity_id is None:
        return
    changed_at = await session.scalar(
        select(Opportunity.baseline_changed_at).where(Opportunity.id == negotiation.opportunity_id)
    )
    if changed_at is not None:
        raise Conflict(
            f"Negotiation {negotiation.id}: the baseline changed and the saving no longer holds",
            type="baseline_changed",
            title="Baseline changed",
        )


__all__ = ["DefaultGuards", "Guards", "raise_if_baseline_changed"]
