"""Batch job that maps unlinked catalog items to canonical items (#672)."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.provider import Provider
from app.db.guard import current_tenant_id
from app.jobs.registry import job
from app.models.item import CatalogItem
from app.services.item_matching import MATCH_JOB, match


def _provider(session: AsyncSession) -> Provider:
    """Build the provider used by this job's model calls; a test seam."""

    return Provider(session=session)


def _ids(value: object) -> list[UUID]:
    if not isinstance(value, list):
        raise ValueError("catalog_item_ids must be a list")
    return [UUID(str(item)) for item in value]


@job(MATCH_JOB)
async def match_catalog_items(session: AsyncSession, payload: dict[str, object]) -> None:
    """Run ``match()`` for each still-unlinked catalog item in the payload.

    A confident match links the item (and backfills its price rows); anything
    else opens one "map this item" review item per catalog item. Nothing here
    creates a canonical item: that stays a human action (#228).
    """

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("match_catalog_items requires tenant context")
    ids = _ids(payload.get("catalog_item_ids"))
    if not ids:
        return
    items = (
        await session.scalars(
            select(CatalogItem)
            .where(
                CatalogItem.tenant_id == tenant_id,
                CatalogItem.id.in_(ids),
                CatalogItem.canonical_item_id.is_(None),
            )
            .order_by(CatalogItem.id)
        )
    ).all()
    if not items:
        return
    provider = _provider(session)
    for item in items:
        await match(session, provider, item)
    await session.flush()


__all__ = ["match_catalog_items"]
