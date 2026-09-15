"""Negotiation policy endpoints: any member reads, only an admin writes."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_role
from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.models.negotiation_policy import NegotiationPolicy
from app.schemas.policy import NegotiationPolicyRead, NegotiationPolicyUpdate
from app.services.policy import get_or_create_policy, update_policy

router = APIRouter(tags=["policy"])


@router.get("/policy", response_model=NegotiationPolicyRead)
async def get_policy(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> NegotiationPolicy:
    """Return the current tenant's negotiation policy, creating defaults on first read."""

    return await get_or_create_policy(session, principal.tenant_id)


@router.put("/policy", response_model=NegotiationPolicyRead)
async def put_policy(
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    patch: NegotiationPolicyUpdate,
) -> NegotiationPolicy:
    """Apply an admin policy patch and return the resulting row."""

    return await update_policy(session, principal.tenant_id, patch, principal)


__all__ = ["router"]
