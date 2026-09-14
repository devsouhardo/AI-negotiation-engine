"""Purchase-order creation and idempotency operations."""

import hashlib
import json
from collections.abc import Mapping
from typing import cast

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.principal import Principal
from app.errors import Conflict, NotFound
from app.models.item import CatalogItem
from app.models.purchase import PurchaseOrder, PurchaseOrderLine
from app.models.supplier import Supplier
from app.schemas.purchase import PurchaseOrderCreate
from app.services.audit import audit, snapshot
from app.services.sites import default_site


def po_hash(payload: BaseModel | Mapping[str, object]) -> str:
    """Hash the validated purchase-order payload in canonical JSON form."""

    value: object = payload.model_dump() if isinstance(payload, BaseModel) else payload
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _purchase_order_exists(po_number: str) -> Conflict:
    return Conflict(
        f"PO {po_number} already exists with different content",
        type="purchase_order_exists",
        title="Purchase order already exists",
    )


async def _existing_order(session: AsyncSession, po_number: str) -> PurchaseOrder | None:
    return cast(
        "PurchaseOrder | None",
        await session.scalar(
            select(PurchaseOrder)
            .options(selectinload(PurchaseOrder.lines))
            .where(PurchaseOrder.po_number == po_number)
        ),
    )


async def _existing_or_raise(
    session: AsyncSession,
    *,
    po_number: str,
    source_hash: str,
) -> PurchaseOrder | None:
    existing = await _existing_order(session, po_number)
    if existing is None:
        return None
    if existing.source_hash == source_hash:
        return existing
    raise _purchase_order_exists(po_number)


async def _validate_lines(session: AsyncSession, payload: PurchaseOrderCreate) -> None:
    """Ensure optional catalog references are tenant-visible before insert."""

    for line in payload.lines:
        if line.catalog_item_id is None:
            continue
        catalog_item = await session.scalar(
            select(CatalogItem).where(CatalogItem.id == line.catalog_item_id)
        )
        if catalog_item is None:
            raise NotFound(f"Catalog item {line.catalog_item_id} was not found")


async def create_purchase_order(
    session: AsyncSession,
    principal: Principal,
    payload: PurchaseOrderCreate,
) -> tuple[PurchaseOrder, bool]:
    """Create a purchase order or replay the exact existing payload.

    The boolean is ``True`` only when this call inserted the order and its
    lines. Replays return the existing row without creating another audit row.
    """

    source_hash = po_hash(payload)
    existing = await _existing_or_raise(
        session,
        po_number=payload.po_number,
        source_hash=source_hash,
    )
    if existing is not None:
        return existing, False

    supplier = await session.scalar(select(Supplier).where(Supplier.id == payload.supplier_id))
    if supplier is None:
        raise NotFound(f"Supplier {payload.supplier_id} was not found")
    await _validate_lines(session, payload)

    default_site_id = None
    if payload.site_id is None or any(line.site_id is None for line in payload.lines):
        default_site_id = (await default_site(session, principal.tenant_id)).id

    order = PurchaseOrder.new(
        tenant_id=principal.tenant_id,
        supplier_id=supplier.id,
        po_number=payload.po_number,
        ordered_at=payload.ordered_at,
        currency=payload.currency,
        source_hash=source_hash,
        site_id=payload.site_id if payload.site_id is not None else default_site_id,
    )
    order.lines = [
        PurchaseOrderLine.new(
            tenant_id=principal.tenant_id,
            purchase_order_id=order.id,
            line_no=line_no,
            catalog_item_id=line.catalog_item_id,
            description=line.description,
            quantity=line.quantity,
            unit=line.unit,
            unit_price=line.unit_price,
            tax_included=line.tax_included,
            tax_rate=line.tax_rate,
            site_id=line.site_id if line.site_id is not None else default_site_id,
        )
        for line_no, line in enumerate(payload.lines, start=1)
    ]

    try:
        async with session.begin_nested():
            session.add(order)
            await session.flush()
    except IntegrityError:
        # A concurrent importer may have won the unique (tenant, po_number)
        # race after our initial lookup. Treat it exactly like a normal replay.
        existing = await _existing_or_raise(
            session,
            po_number=payload.po_number,
            source_hash=source_hash,
        )
        if existing is not None:
            return existing, False
        raise

    await audit(
        session,
        action="purchase_order.create",
        entity_type="purchase_order",
        entity_id=order.id,
        after=cast("dict[str, object]", snapshot(order)),
        actor=principal,
    )
    await session.flush()
    return order, True


__all__ = ["create_purchase_order", "po_hash"]
