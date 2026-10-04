"""Nightly and event-driven opportunity scan: ``@job("scan_opportunities")``.

Payload is ``{"canonical_item_id": "<uuid>"}`` for the single-item
rescan ``app/jobs/normalize.py`` already enqueues after normalization
changes an item's prices (#231, merged), ``{"canonical_item_ids": [...]}``
for a multi-item rescan, or ``{}``/``{"all": true}`` for the nightly full
scan the cron registry enqueues (``app/jobs/cron.py``). Each scanned item's
supplier recommendation (#267) is refreshed in the same pass.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.db.tenant import with_tenant
from app.jobs.registry import job
from app.models.item import CanonicalItem
from app.models.tenant import Tenant
from app.services import opportunities as opportunities_service
from app.services import recommendation as recommendation_service


async def _scan_tenant(session: AsyncSession, tenant_id: UUID, item_ids: list[UUID] | None) -> None:
    filters = [] if item_ids is None else [CanonicalItem.id.in_(item_ids)]
    items = (await session.scalars(select(CanonicalItem).where(*filters))).all()
    for item in items:
        await opportunities_service.scan_item(session, item)
        await recommendation_service.refresh(session, item.id)
        await session.flush()


def _item_ids(payload: dict[str, object]) -> list[UUID] | None:
    single = payload.get("canonical_item_id")
    if single:
        return [UUID(str(single))]
    many = payload.get("canonical_item_ids")
    if isinstance(many, list):
        return [UUID(str(value)) for value in many]
    return None


@job("scan_opportunities")
async def scan_opportunities(session: AsyncSession, payload: dict[str, object]) -> None:
    """Recompute every tenant's opportunities, or the fan-out job's one tenant."""

    item_ids = _item_ids(payload)
    scoped_tenant = current_tenant_id.get()
    if scoped_tenant is not None:
        await _scan_tenant(session, scoped_tenant, item_ids)
        return

    tenant_ids = list((await session.scalars(select(Tenant.id).order_by(Tenant.id))).all())
    # with_tenant owns the transaction for each tenant in turn; the tenant
    # lookup above autobegins one that must be closed first (mirrors
    # jobs/supplier_score.py).
    await session.commit()
    for tenant_id in tenant_ids:
        async with with_tenant(session, tenant_id):
            await _scan_tenant(session, tenant_id, item_ids)


__all__ = ["scan_opportunities"]
