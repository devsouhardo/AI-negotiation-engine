"""A second supplier mapped onto an existing canonical item gets a pack and normalizes (#759)."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.jobs.normalize import normalize_observations
from app.models.audit import AuditLog
from app.models.item import CatalogItem, ItemPack
from app.models.price_observation import PriceObservation, SourceType
from app.models.purchase import PurchaseOrder, PurchaseOrderLine
from app.models.review import ReviewItem
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.services.review import route_to_review
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

type Headers = dict[str, str]


async def _tenant(db: AsyncSession) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"Pack {suffix}", f"pack-{suffix}")
    db.add(tenant)
    await db.commit()
    async with with_tenant(db, tenant.id):
        db.add(TenantSettings.new(tenant.id))
        await db.flush()
    return tenant


async def _supplier_item(
    db: AsyncSession, tenant: Tenant, supplier_name: str, price: str
) -> tuple[UUID, PriceObservation]:
    """One supplier, its catalog item and one PO price for a 25 lb case, quoted per each."""

    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id, name=supplier_name, normalized_name=supplier_name.casefold()
        )
        db.add(supplier)
        await db.flush()
        catalog = CatalogItem.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            supplier_sku=None,
            description="Romaine 25 lb case",
        )
        order = PurchaseOrder.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            po_number=f"PO-{uuid4().hex[:6]}",
            ordered_at=date(2026, 9, 1),
            currency="USD",
            source_hash=uuid4().hex,
        )
        db.add_all([catalog, order])
        await db.flush()
        line = PurchaseOrderLine.new(
            tenant_id=tenant.id,
            purchase_order_id=order.id,
            line_no=1,
            catalog_item_id=catalog.id,
            description=catalog.description,
            quantity=Decimal(4),
            unit="each",
            unit_price=Decimal(price),
        )
        db.add(line)
        await db.flush()
        observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=None,
            supplier_id=supplier.id,
            source_type=SourceType.PO,
            source_id=line.id,
            observed_at=datetime(2026, 9, 1, tzinfo=UTC),
            quoted_price=Decimal(price),
            quoted_unit="each",
            quantity=Decimal(4),
            currency="USD",
            tax_included=False,
        )
        db.add(observation)
        await db.flush()
        return catalog.id, observation


async def _map(
    client: httpx.AsyncClient, headers: Headers, catalog_id: UUID, body: dict[str, object]
) -> dict[str, object]:
    response = await client.post(f"/catalog-items/{catalog_id}/map", headers=headers, json=body)
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _map_first_with_pack(
    client: httpx.AsyncClient, headers: Headers, catalog_id: UUID
) -> tuple[UUID, UUID]:
    """Map the first supplier by creating Romaine (lb) with a confirmed 25 lb case."""

    body = await _map(
        client,
        headers,
        catalog_id,
        {
            "create_item": {
                "name": "Romaine",
                "base_unit": "lb",
                "pack_name": "25 lb case",
                "units_per_pack": "25",
            }
        },
    )
    canonical_item_id = UUID(str(body["canonical_item_id"]))
    return canonical_item_id, UUID(str(body["item_pack_id"]))


async def _normalize(db: AsyncSession, tenant: Tenant, *rows: PriceObservation) -> None:
    # Mapping updates rows in bulk, so the session's copies are stale until refreshed.
    async with with_tenant(db, tenant.id):
        for row in rows:
            await db.refresh(row)
        await normalize_observations(db, {"observation_ids": [str(row.id) for row in rows]})
        for row in rows:
            await db.refresh(row)


@pytest.mark.asyncio
async def test_second_supplier_picks_the_existing_pack_and_both_normalize(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., Headers],
) -> None:
    tenant = await _tenant(db)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    bayline, bayline_price = await _supplier_item(db, tenant, "Bayline Produce Co.", "31.50")
    harbor, harbor_price = await _supplier_item(db, tenant, "Harborline Foods", "30.00")

    canonical_item_id, pack_id = await _map_first_with_pack(client, headers, bayline)
    mapped = await _map(
        client,
        headers,
        harbor,
        {"canonical_item_id": str(canonical_item_id), "item_pack_id": str(pack_id)},
    )
    await _normalize(db, tenant, bayline_price, harbor_price)

    assert mapped["item_pack_id"] == str(pack_id)
    assert harbor_price.item_pack_id == pack_id
    assert (bayline_price.normalization_status, bayline_price.normalized_unit_price) == (
        "normalized",
        Decimal("1.26"),
    )
    assert (harbor_price.normalization_status, harbor_price.normalized_unit_price) == (
        "normalized",
        Decimal("1.2"),
    )
    # An existing pack or a new one, never both. The 422 rolls the session back, so last.
    both = await client.post(
        f"/catalog-items/{harbor}/map",
        headers=headers,
        json={
            "canonical_item_id": str(canonical_item_id),
            "item_pack_id": str(pack_id),
            "new_pack": {"pack_name": "case", "units_per_pack": "25"},
        },
    )
    assert both.status_code == 422


@pytest.mark.asyncio
async def test_confirm_pack_on_a_packless_supplier_item_reattaches_its_rows(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., Headers],
) -> None:
    tenant = await _tenant(db)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    bayline, _ = await _supplier_item(db, tenant, "Bayline Produce Co.", "31.50")
    harbor, harbor_price = await _supplier_item(db, tenant, "Harborline Foods", "30.00")
    canonical_item_id, pack_id = await _map_first_with_pack(client, headers, bayline)
    await _map(client, headers, harbor, {"canonical_item_id": str(canonical_item_id)})
    await _normalize(db, tenant, harbor_price)
    async with with_tenant(db, tenant.id):
        review = await db.scalar(
            select(ReviewItem).where(
                ReviewItem.tenant_id == tenant.id, ReviewItem.kind == "pack_unresolved"
            )
        )
    assert harbor_price.normalization_status == "unresolved"
    assert review is not None
    assert (review.subject_type, review.subject_id) == ("catalog_item", harbor)
    listed = await client.get("/review?kind=pack_unresolved", headers=headers)
    assert listed.json()[0]["subject_summary"] == "Romaine 25 lb case · Harborline Foods"

    resolved = await client.post(
        f"/review/{review.id}/resolve",
        headers=headers,
        json={"action": "confirm_pack", "units_per_pack": "25"},
    )
    await _normalize(db, tenant, harbor_price)
    async with with_tenant(db, tenant.id):
        attached = await db.scalar(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant.id,
                AuditLog.action == "price_observation.pack_attach",
            )
        )

    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "resolved"
    # The same 25 lb case is reused rather than duplicated.
    assert harbor_price.item_pack_id == pack_id
    assert (harbor_price.normalization_status, harbor_price.normalized_unit_price) == (
        "normalized",
        Decimal("1.2"),
    )
    assert attached is not None
    assert attached.after is not None
    assert attached.after["price_observation_ids"] == [str(harbor_price.id)]

    # A pack, once attached, is history: it never changes again.
    with pytest.raises(DBAPIError, match="append-only"):
        async with with_tenant(db, tenant.id):
            await db.execute(
                text("UPDATE price_observation SET item_pack_id = NULL WHERE id = :id"),
                {"id": harbor_price.id},
            )
    await db.rollback()


@pytest.mark.asyncio
async def test_confirm_pack_on_a_review_opened_on_the_canonical_item_resolves(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., Headers],
) -> None:
    """Pack reviews opened before #759 point at the canonical item; they resolve too."""

    tenant = await _tenant(db)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    bayline, _ = await _supplier_item(db, tenant, "Bayline Produce Co.", "31.50")
    harbor, harbor_price = await _supplier_item(db, tenant, "Harborline Foods", "40.00")
    canonical_item_id, pack_id = await _map_first_with_pack(client, headers, bayline)
    await _map(client, headers, harbor, {"canonical_item_id": str(canonical_item_id)})
    async with with_tenant(db, tenant.id):
        review = await route_to_review(
            db,
            kind="pack_unresolved",
            subject_type="canonical_item",
            subject_id=canonical_item_id,
            reason="Normalization requires review: pack_unconfirmed",
            dedupe_key=f"normalization:pack_unresolved:{canonical_item_id}",
        )

    resolved = await client.post(
        f"/review/{review.id}/resolve",
        headers=headers,
        json={"action": "confirm_pack", "units_per_pack": "40"},
    )
    await _normalize(db, tenant, harbor_price)
    async with with_tenant(db, tenant.id):
        pack = await db.scalar(select(ItemPack).where(ItemPack.id == harbor_price.item_pack_id))

    assert resolved.status_code == 200, resolved.text
    assert pack is not None
    assert pack.id != pack_id
    assert (pack.pack_name, pack.units_per_pack, pack.confirmed) == ("40 lb", Decimal(40), True)
    assert harbor_price.normalized_unit_price == Decimal("1")


COVERS = [
    "GET /review",
    "POST /catalog-items/{catalog_item_id}/map",
    "POST /review/{item_id}/resolve",
]
