"""Admin-only tenant settings endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_role
from app.auth.principal import Principal
from app.db.tenant import tenant_session
from app.models.tenant_settings import TenantSettings
from app.schemas.settings import TenantSettingsRead, TenantSettingsUpdate
from app.services.settings import get_or_create_settings, update_settings

router = APIRouter(tags=["settings"])


@router.get("/settings", response_model=TenantSettingsRead)
async def get_settings(
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> TenantSettings:
    """Return the current tenant's settings, creating defaults on first read."""

    return await get_or_create_settings(session, principal.tenant_id)


@router.put("/settings", response_model=TenantSettingsRead)
async def put_settings(
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    patch: TenantSettingsUpdate,
) -> TenantSettings:
    """Apply an admin settings patch and return the resulting row."""

    return await update_settings(session, principal.tenant_id, patch, principal)


__all__ = ["router"]
