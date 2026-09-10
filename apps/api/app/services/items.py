"""Item-pack business operations shared by API and review workflows."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.errors import Conflict, NotFound, ValidationFailed
from app.models.item import ItemPack
from app.services.audit import audit, snapshot


async def confirm_pack(
    session: AsyncSession,
    principal: Principal,
    pack_id: UUID,
    units_per_pack: Decimal | None,
) -> ItemPack:
    """Confirm a pack after resolving its quantity in the canonical base unit."""

    pack = await session.scalar(select(ItemPack).where(ItemPack.id == pack_id))
    if pack is None:
        raise NotFound(f"Item pack {pack_id} was not found")

    if pack.confirmed:
        if units_per_pack is None or units_per_pack == pack.units_per_pack:
            return pack
        raise Conflict(
            "A confirmed pack cannot change its units-per-pack relationship",
            type="pack_already_confirmed",
            title="Pack already confirmed",
        )

    resolved_units = units_per_pack if units_per_pack is not None else pack.units_per_pack
    if resolved_units is None:
        raise Conflict(
            "units_per_pack is required to confirm this unresolved pack",
            type="pack_unresolved",
            title="Pack unresolved",
        )
    if resolved_units <= 0:
        raise ValidationFailed("units_per_pack must be greater than zero")

    before = snapshot(pack)
    pack.units_per_pack = resolved_units
    pack.confirmed = True
    pack.confirmed_by = principal.user_id
    pack.confirmed_at = datetime.now(UTC)
    await audit(
        session,
        action="pack.confirm",
        entity_type="item_pack",
        entity_id=pack.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(pack)),
        actor=principal,
    )
    await session.flush()
    await session.refresh(pack)
    return pack


__all__ = ["confirm_pack"]
