"""Negotiation lifecycle endpoints that are not part of the FSM itself."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require
from app.auth.permissions import Permission
from app.auth.principal import Principal
from app.db.guard import current_tenant_id
from app.db.tenant import tenant_session
from app.errors import Conflict, NotFound
from app.models.negotiation import Negotiation, NegotiationMessage
from app.routers.approvals import serialize_approval
from app.schemas.approval import ApprovalOut
from app.services import approvals as approvals_service

router = APIRouter(prefix="/negotiations", tags=["negotiations"])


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


@router.post("/{negotiation_id}/submit", response_model=ApprovalOut)
async def submit_negotiation(
    negotiation_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.NEGOTIATION_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ApprovalOut:
    """Submit the current draft ask: compute risk and policy, then route its approval."""

    negotiation = await _negotiation_or_404(session, negotiation_id)
    message = _current_draft_message(negotiation)
    approval = await approvals_service.request(session, message, principal)
    return await serialize_approval(session, approval, principal)


__all__ = ["router"]
