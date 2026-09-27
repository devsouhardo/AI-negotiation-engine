"""Tenant settings endpoints: admin-only read/write, plus a display-only read for any role."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_role
from app.auth.principal import Principal, current_principal
from app.config import get_settings as get_app_settings
from app.db.tenant import tenant_session
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.schemas.settings import TenantDisplaySettings, TenantSettingsRead, TenantSettingsUpdate
from app.services.settings import get_or_create_settings, update_settings

router = APIRouter(tags=["settings"])


async def _to_settings_read(
    session: AsyncSession, principal: Principal, settings_row: TenantSettings
) -> TenantSettingsRead:
    app_settings = get_app_settings()
    tenant = await session.scalar(select(Tenant).where(Tenant.id == principal.tenant_id))
    formatted_key = (
        f"in+{tenant.ingest_key}@{app_settings.INBOUND_EMAIL_DOMAIN}"
        if tenant and tenant.ingest_key
        else None
    )
    read = TenantSettingsRead.model_validate(settings_row)
    read.ingest_key = formatted_key
    read.ingest_address = formatted_key
    return read


@router.get("/settings", response_model=TenantSettingsRead)
async def get_settings(
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> TenantSettingsRead:
    """Return the current tenant's settings, creating defaults on first read."""

    settings_row = await get_or_create_settings(session, principal.tenant_id)
    return await _to_settings_read(session, principal, settings_row)


@router.get("/settings/display", response_model=TenantDisplaySettings)
async def get_display_settings(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> TenantDisplaySettings:
    """Return the handful of settings any tenant member may read to format a screen."""

    settings_row = await get_or_create_settings(session, principal.tenant_id)
    return TenantDisplaySettings(
        timezone=settings_row.timezone, base_currency=settings_row.base_currency
    )


@router.put("/settings", response_model=TenantSettingsRead)
async def put_settings(
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    patch: TenantSettingsUpdate,
) -> TenantSettingsRead:
    """Apply an admin settings patch and return the resulting row."""

    settings_row = await update_settings(session, principal.tenant_id, patch, principal)
    return await _to_settings_read(session, principal, settings_row)


__all__ = ["router"]
