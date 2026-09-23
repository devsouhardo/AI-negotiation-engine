"""Digest preview for the caller and the caller's own opt-out (#268)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import NotFound
from app.models.digest import UserSettings
from app.models.tenant import AppUser
from app.models.tenant_settings import TenantSettings
from app.services import digest as digest_service

router = APIRouter(tags=["digest"])


class DigestSettingsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    digest_opt_out: bool
    tenant_digest_enabled: bool


class DigestSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    digest_opt_out: bool


async def _user_or_404(session: AsyncSession, principal: Principal) -> AppUser:
    user = await session.get(AppUser, principal.user_id)
    if user is None:
        raise NotFound("User was not found")
    return user


async def _settings_out(session: AsyncSession, principal: Principal) -> DigestSettingsOut:
    tenant_enabled = await session.scalar(
        select(TenantSettings.digest_enabled).where(TenantSettings.tenant_id == principal.tenant_id)
    )
    opt_out = await session.scalar(
        select(UserSettings.digest_opt_out).where(
            UserSettings.tenant_id == principal.tenant_id,
            UserSettings.user_id == principal.user_id,
        )
    )
    return DigestSettingsOut(
        digest_opt_out=bool(opt_out),
        tenant_digest_enabled=True if tenant_enabled is None else tenant_enabled,
    )


@router.get("/digest/preview", response_class=HTMLResponse)
async def preview_digest(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> HTMLResponse:
    """Render exactly what this week's job would send the caller; sends nothing."""

    user = await _user_or_404(session, principal)
    digest = await digest_service.build(session, user)
    return HTMLResponse(digest_service.render_html(digest))


@router.get("/me/digest", response_model=DigestSettingsOut)
async def get_my_digest(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> DigestSettingsOut:
    return await _settings_out(session, principal)


@router.put("/me/digest", response_model=DigestSettingsOut)
async def put_my_digest(
    payload: DigestSettingsIn,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> DigestSettingsOut:
    """Opt the caller in or out; the row is created on first write."""

    row = await session.scalar(
        select(UserSettings).where(
            UserSettings.tenant_id == principal.tenant_id,
            UserSettings.user_id == principal.user_id,
        )
    )
    if row is None:
        row = UserSettings(tenant_id=principal.tenant_id, user_id=principal.user_id)
        session.add(row)
    row.digest_opt_out = payload.digest_opt_out
    await session.flush()
    return await _settings_out(session, principal)


__all__ = ["router"]
