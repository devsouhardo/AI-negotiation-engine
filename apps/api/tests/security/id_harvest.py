"""Collect one tenant's own row ids for the cross-tenant fuzz sweep (issue 276).

``harvest_ids`` reads the primary key of every ``TenantMixin`` table for the
given tenant, plus ``job`` -- deliberately RLS-exempt (``app/db/rls_exempt.txt``:
"worker dequeues across tenants; handlers open with_tenant themselves") but
still a genuinely tenant-scoped table that ``GET /jobs/{job_id}`` maps a path
parameter to, and therefore needs an id source of its own here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

from app.db.base import Base, TenantMixin
from app.db.tenant import with_tenant
from app.models.job import Job
from sqlalchemy import select

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

__all__ = ["harvest_ids"]

_MAX_IDS_PER_TABLE: Final = 5


def _tenant_mixin_models() -> list[type[Any]]:
    """Every mapped class that mixes in ``TenantMixin``, in a stable order."""

    models = [
        mapper.class_ for mapper in Base.registry.mappers if TenantMixin in mapper.class_.__mro__
    ]
    return sorted(models, key=lambda model: model.__tablename__)


async def harvest_ids(session: AsyncSession, tenant_id: UUID) -> dict[str, list[UUID]]:
    """Return up to 5 ids per tenant-scoped table owned by ``tenant_id``."""

    ids_by_table: dict[str, list[UUID]] = {}
    async with with_tenant(session, tenant_id):
        for model in _tenant_mixin_models():
            rows = (
                await session.scalars(
                    select(model.id)
                    .where(model.tenant_id == tenant_id)
                    .order_by(model.id)
                    .limit(_MAX_IDS_PER_TABLE)
                )
            ).all()
            ids_by_table[model.__tablename__] = list(rows)

        # Job has no RLS policy at all (it is a worker-dequeue table, not a
        # per-request one), so the ordinary with_tenant-scoped SELECT above
        # would still return every tenant's rows for it. Filter explicitly
        # in Python instead of relying on the (absent) policy.
        job_rows = (
            await session.scalars(
                select(Job.id)
                .where(Job.tenant_id == tenant_id)
                .order_by(Job.id)
                .limit(_MAX_IDS_PER_TABLE)
            )
        ).all()
        ids_by_table["job"] = list(job_rows)

    return ids_by_table
