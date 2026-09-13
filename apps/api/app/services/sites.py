"""Site persistence helpers."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.site import DEFAULT_SITE_COUNTRY, DEFAULT_SITE_NAME, Site


async def default_site(session: AsyncSession, tenant_id: UUID) -> Site:
    """Return the tenant's default site, creating it exactly once on demand."""

    site = await session.scalar(
        select(Site).where(Site.tenant_id == tenant_id, Site.is_default.is_(True))
    )
    if site is not None:
        return site

    site = Site.new(
        tenant_id=tenant_id,
        name=DEFAULT_SITE_NAME,
        country=DEFAULT_SITE_COUNTRY,
        is_default=True,
    )
    try:
        async with session.begin_nested():
            session.add(site)
            await session.flush()
    except IntegrityError:
        existing = await session.scalar(
            select(Site).where(Site.tenant_id == tenant_id, Site.is_default.is_(True))
        )
        if existing is None:
            raise
        return existing
    return site


__all__ = ["default_site"]
