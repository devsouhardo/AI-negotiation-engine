"""Negotiation policy endpoints: any member reads, only an admin writes."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_role
from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.models.negotiation_policy import NegotiationPolicy
from app.rules.autonomy import options as autonomy_options
from app.schemas.policy import AutonomyOptionRead, NegotiationPolicyRead, NegotiationPolicyUpdate
from app.services import autonomy, platform_flags
from app.services.policy import get_or_create_policy, update_policy

router = APIRouter(tags=["policy"])


async def _read(session: AsyncSession, policy: NegotiationPolicy) -> NegotiationPolicyRead:
    """The policy row plus the autonomy ladder as the policy screen shows it."""

    gates = await platform_flags.gates_passed(session)
    read = NegotiationPolicyRead.model_validate(policy)
    read.autonomy_level = await autonomy.current_level(session, policy.tenant_id)
    read.autonomy_options = [
        AutonomyOptionRead(
            level=option.level,
            label=option.label,
            enabled=option.enabled,
            reason=option.reason,
        )
        for option in autonomy_options(gates_passed=gates)
    ]
    return read


@router.get("/policy", response_model=NegotiationPolicyRead)
async def get_policy(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> NegotiationPolicyRead:
    """Return the current tenant's negotiation policy, creating defaults on first read."""

    return await _read(session, await get_or_create_policy(session, principal.tenant_id))


@router.put("/policy", response_model=NegotiationPolicyRead)
async def put_policy(
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    patch: NegotiationPolicyUpdate,
) -> NegotiationPolicyRead:
    """Apply an admin policy patch and return the resulting row."""

    return await _read(session, await update_policy(session, principal.tenant_id, patch, principal))


__all__ = ["router"]
