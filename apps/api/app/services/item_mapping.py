"""The human path that maps one catalog item to a canonical item (#672, #228).

A buyer either picks an existing canonical item (optionally with one of its
packs or a new one) or explicitly creates one (name, base unit, optionally one
pack). Both the review queue's ``link_item`` action and the ``/items`` mapping
form go through ``map_catalog_item``; Confirm pack on a supplier item's review
item goes through ``confirm_supplier_pack`` (#759).
"""

from decimal import Decimal
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.errors import Conflict, NotFound, ValidationFailed
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.schemas.item import NewPack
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


async def _new_pack(
    session: AsyncSession,
    canonical_item: CanonicalItem,
    pack_name: str,
    units_per_pack: Decimal | None,
    actor: Actor | None,
) -> ItemPack:
    pack = ItemPack.new(
        tenant_id=canonical_item.tenant_id,
        canonical_item_id=canonical_item.id,
        pack_name=pack_name,
        units_per_pack=units_per_pack,
    )
    try:
        async with session.begin_nested():
            session.add(pack)
            await session.flush()
    except IntegrityError as error:
        raise Conflict(
            f"{canonical_item.name} already has a pack named {pack_name!r}",
            type="item_pack_exists",
            title="Pack already exists",
        ) from error
    # A person typed the units, so the pack is confirmed, not guessed.
    if units_per_pack is not None and isinstance(actor, Principal):
        await confirm_pack(session, actor, pack.id, units_per_pack)
    return pack


async def map_catalog_item(  # noqa: PLR0913 -- one target and one optional pack choice
    session: AsyncSession,
    catalog_item: CatalogItem,
    *,
    canonical_item_id: UUID | None,
    create_item: NewCanonicalItem | None,
    actor: Actor | None,
    item_pack_id: UUID | None = None,
    new_pack: NewPack | None = None,
) -> CanonicalItem:
    """Link ``catalog_item`` to a chosen or newly created canonical item and its pack."""

    canonical_item: CanonicalItem | None = None
    pack: ItemPack | None = None
    if canonical_item_id is not None:
        canonical_item = await session.scalar(
            select(CanonicalItem).where(CanonicalItem.id == canonical_item_id)
        )
        if canonical_item is None:
            raise NotFound(f"Canonical item {canonical_item_id} was not found")
        if item_pack_id is not None:
            pack = await session.scalar(select(ItemPack).where(ItemPack.id == item_pack_id))
            if pack is None or pack.canonical_item_id != canonical_item.id:
                raise ValidationFailed(
                    "item_pack_id does not belong to canonical_item_id",
                    type="pack_item_mismatch",
                    title="Pack does not belong to item",
                )
        elif new_pack is not None:
            pack = await _new_pack(
                session, canonical_item, new_pack.pack_name, new_pack.units_per_pack, actor
            )
    elif create_item is not None:
        canonical_item = await _create_canonical(
            session, catalog_item.tenant_id, create_item, actor
        )
        if create_item.pack_name is not None:
            pack = await _new_pack(
                session, canonical_item, create_item.pack_name, create_item.units_per_pack, actor
            )
    if canonical_item is None:  # pragma: no cover - schema validation guarantees a target
        raise RuntimeError("map_catalog_item has no target")

    catalog_item.match_confidence = Decimal("1")
    await link(
        session,
        catalog_item,
        canonical_item,
        "human",
        actor,
        item_pack_id=None if pack is None else pack.id,
    )
    return canonical_item


async def confirm_supplier_pack(
    session: AsyncSession,
    catalog_item: CatalogItem,
    units_per_pack: Decimal,
    actor: Principal,
) -> None:
    """Give a mapped supplier item a confirmed pack, and its blocked rows with it (#759).

    The canonical item's confirmed pack with the same units is reused; otherwise
    a pack named after its units (``25 lb``) is created and confirmed.
    """

    canonical_item = await session.scalar(
        select(CanonicalItem).where(CanonicalItem.id == catalog_item.canonical_item_id)
    )
    if canonical_item is None:
        raise NotFound(f"Catalog item {catalog_item.id} is not mapped to a canonical item")
    pack = await session.scalar(
        select(ItemPack)
        .where(
            ItemPack.canonical_item_id == canonical_item.id,
            ItemPack.confirmed.is_(True),
            ItemPack.units_per_pack == units_per_pack,
        )
        .order_by(ItemPack.created_at, ItemPack.id)
        .limit(1)
    )
    if pack is None:
        name = f"{units_per_pack.normalize():f} {canonical_item.base_unit}"
        pack = await _new_pack(session, canonical_item, name, units_per_pack, actor)
    await link(session, catalog_item, canonical_item, "human", actor, item_pack_id=pack.id)


__all__ = ["confirm_supplier_pack", "map_catalog_item"]
