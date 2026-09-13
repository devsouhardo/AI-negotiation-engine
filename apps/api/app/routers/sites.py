"""Tenant site and legal-entity endpoints."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_role
from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import Conflict, NotFound
from app.models.site import Site
from app.schemas.site import SiteCreate, SiteOut, SitePatch
from app.services.audit import audit, snapshot
from app.services.settings import get_or_create_settings
from app.services.sites import default_site

router = APIRouter(prefix="/sites", tags=["sites"])


def _site_conflict(existing: Site, *, default: bool = False) -> Conflict:
    if default:
        return Conflict(
            f"A default site already exists with id {existing.id}",
            type="default_site_exists",
            title="Default site already exists",
        )
    return Conflict(
        f"Site already exists with id {existing.id}",
        type="site_exists",
        title="Site already exists",
    )


async def _site_or_404(session: AsyncSession, site_id: UUID) -> Site:
    site = await session.scalar(select(Site).where(Site.id == site_id))
    if site is None:
        raise NotFound(f"Site {site_id} was not found")
    return site


@router.get("", response_model=list[SiteOut])
async def list_sites(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> list[Site]:
    """List sites, creating the initial default site when needed."""

    await default_site(session, _.tenant_id)
    return list(
        (
            await session.scalars(select(Site).order_by(Site.is_default.desc(), Site.name, Site.id))
        ).all()
    )


@router.post("", response_model=SiteOut, status_code=201)
async def create_site(
    payload: SiteCreate,
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Site:
    """Create a site only after the tenant opts out of single-site mode."""

    settings = await get_or_create_settings(session, principal.tenant_id)
    if settings.single_site:
        raise Conflict(
            "Sites cannot be added while single_site is enabled",
            type="single_site_enabled",
            title="Single-site mode is enabled",
        )
    existing = await session.scalar(
        select(Site).where(Site.name == payload.name, Site.tenant_id == principal.tenant_id)
    )
    if existing is not None:
        raise _site_conflict(existing)
    if payload.is_default:
        existing_default = await session.scalar(
            select(Site).where(
                Site.tenant_id == principal.tenant_id,
                Site.is_default.is_(True),
            )
        )
        if existing_default is not None:
            raise _site_conflict(existing_default, default=True)

    site = Site.new(
        tenant_id=principal.tenant_id,
        name=payload.name,
        country=payload.country,
        is_default=payload.is_default,
        address=payload.address,
    )
    try:
        async with session.begin_nested():
            session.add(site)
            await session.flush()
    except IntegrityError as exc:
        existing = await session.scalar(
            select(Site).where(Site.name == site.name, Site.tenant_id == principal.tenant_id)
        )
        if existing is not None:
            raise _site_conflict(existing) from exc
        raise
    await session.refresh(site)
    await audit(
        session,
        action="site.create",
        entity_type="site",
        entity_id=site.id,
        after=cast("dict[str, object]", snapshot(site)),
        actor=principal,
    )
    await session.flush()
    return site


@router.patch("/{site_id}", response_model=SiteOut)
async def patch_site(
    site_id: UUID,
    payload: SitePatch,
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Site:
    """Update site details while preserving the default-site invariant."""

    site = await _site_or_404(session, site_id)
    before = snapshot(site)
    if "name" in payload.model_fields_set and payload.name is not None:
        existing = await session.scalar(
            select(Site).where(
                Site.tenant_id == principal.tenant_id,
                Site.name == payload.name,
                Site.id != site.id,
            )
        )
        if existing is not None:
            raise _site_conflict(existing)
        site.name = payload.name
    if "country" in payload.model_fields_set and payload.country is not None:
        site.country = payload.country
    if "address" in payload.model_fields_set:
        site.address = payload.address
    if "is_default" in payload.model_fields_set and payload.is_default is not None:
        if payload.is_default and not site.is_default:
            existing_default = await session.scalar(
                select(Site).where(
                    Site.tenant_id == principal.tenant_id,
                    Site.is_default.is_(True),
                    Site.id != site.id,
                )
            )
            if existing_default is not None:
                raise _site_conflict(existing_default, default=True)
            site.is_default = True
        elif not payload.is_default and site.is_default:
            raise Conflict(
                "A tenant must keep one default site",
                type="default_site_required",
                title="Default site required",
            )

    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        existing = await session.scalar(
            select(Site).where(
                Site.tenant_id == principal.tenant_id,
                Site.name == site.name,
                Site.id != site.id,
            )
        )
        if existing is not None:
            raise _site_conflict(existing) from exc
        raise
    await session.refresh(site)
    await audit(
        session,
        action="site.update",
        entity_type="site",
        entity_id=site.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(site)),
        actor=principal,
    )
    await session.flush()
    return site


__all__ = ["router"]
