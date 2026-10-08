"""The human path that maps one catalog item to a canonical item (#672, #228).

A buyer either picks an existing canonical item or explicitly creates one
(name, base unit, optionally one pack). Both the review queue's ``link_item``
action and the ``/items`` mapping form go through ``map_catalog_item``.
"""

from decimal import Decimal
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.errors import Conflict, NotFound
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.schemas.review import NewCanonicalItem
from app.services.audit import Actor, audit, snapshot
from app.services.item_matching import link
from app.services.items import confirm_pack


async def _create_canonical(
    session: AsyncSession,
    tenant_id: UUID,
    create_item: NewCanonicalItem,
    actor: Actor | None,
) -> CanonicalItem:
    existing = await session.scalar(
        select(CanonicalItem).where(CanonicalItem.name == create_item.name)
    )
    if existing is not None:
        raise Conflict(
            f"Canonical item already exists with id {existing.id}",
            type="canonical_item_exists",
            title="Canonical item already exists",
        )
    canonical_item = CanonicalItem.new(
        tenant_id=tenant_id,
        name=create_item.name,
        base_unit=create_item.base_unit,
        category=create_item.category,
    )
    try:
        async with session.begin_nested():
            session.add(canonical_item)
            await session.flush()
    except IntegrityError as error:
        raise Conflict(
            "A canonical item with this name already exists",
            type="canonical_item_exists",
            title="Canonical item already exists",
        ) from error
    await audit(
        session,
        action="canonical_item.create",
        entity_type="canonical_item",
        entity_id=canonical_item.id,
        after=cast("dict[str, object]", snapshot(canonical_item)),
        actor=actor,
    )
    return canonical_item


async def map_catalog_item(
    session: AsyncSession,
    catalog_item: CatalogItem,
    *,
    canonical_item_id: UUID | None,
    create_item: NewCanonicalItem | None,
    actor: Actor | None,
) -> CanonicalItem:
    """Link ``catalog_item`` to a chosen or newly created canonical item."""

    canonical_item: CanonicalItem | None = None
    if canonical_item_id is not None:
        canonical_item = await session.scalar(
            select(CanonicalItem).where(CanonicalItem.id == canonical_item_id)
        )
        if canonical_item is None:
            raise NotFound(f"Canonical item {canonical_item_id} was not found")
    elif create_item is not None:
        canonical_item = await _create_canonical(
            session, catalog_item.tenant_id, create_item, actor
        )
        if create_item.pack_name is not None:
            pack = ItemPack.new(
                tenant_id=catalog_item.tenant_id,
                canonical_item_id=canonical_item.id,
                pack_name=create_item.pack_name,
                units_per_pack=create_item.units_per_pack,
            )
            session.add(pack)
            await session.flush()
            # A person typed the units, so the pack is confirmed, not guessed.
            if create_item.units_per_pack is not None and isinstance(actor, Principal):
                await confirm_pack(session, actor, pack.id, create_item.units_per_pack)
            catalog_item.item_pack_id = pack.id
    if canonical_item is None:  # pragma: no cover - schema validation guarantees a target
        raise RuntimeError("map_catalog_item has no target")

    catalog_item.match_confidence = Decimal("1")
    await link(session, catalog_item, canonical_item, "human", actor)
    return canonical_item


__all__ = ["map_catalog_item"]
