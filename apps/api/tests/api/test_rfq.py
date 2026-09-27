"""Purchase request to RFQ creation and RFQ email draft API tests (#232)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.item import CatalogItem
from app.models.supplier import ContactSource, Supplier, SupplierContact
from app.models.tenant import Tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

COVERS = [
    "GET /rfqs/{rfq_id}/drafts",
    "POST /items",
    "POST /purchase-requests",
    "POST /purchase-requests/{request_id}/rfq",
    "POST /rfqs/{rfq_id}/mark-sent",
]


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    tenant = Tenant.new(f"Rfq Draft {label}", f"org-rfq-draft-{label}", slug=f"rfq-draft-{label}")
    db.add(tenant)
    await db.flush()
    return tenant


async def _canonical_item(
    client: httpx.AsyncClient, headers: dict[str, str], name: str = "Nitrile Gloves"
) -> dict[str, object]:
    response = await client.post(
        "/items", headers=headers, json={"name": name, "base_unit": "each"}
    )
    assert response.status_code == 201
    return cast("dict[str, object]", response.json())


async def _supplier_with_contact(
    db: AsyncSession, tenant_id: UUID, name: str, email: str
) -> Supplier:
    async with with_tenant(db, tenant_id):
        supplier = Supplier.new(tenant_id=tenant_id, name=name, normalized_name=name.lower())
        db.add(supplier)
        await db.flush()
        contact = SupplierContact.new(
            tenant_id=tenant_id,
            supplier_id=supplier.id,
            email=email,
            source=ContactSource.MANUAL,
        )
        db.add(contact)
        await db.flush()
    return supplier


async def _catalog_item(
    db: AsyncSession,
    tenant_id: UUID,
    supplier_id: UUID,
    canonical_item_id: UUID,
    *,
    updated_at: datetime | None = None,
) -> CatalogItem:
    async with with_tenant(db, tenant_id):
        catalog = CatalogItem.new(
            tenant_id=tenant_id,
            supplier_id=supplier_id,
            supplier_sku=None,
            description="seed catalog entry",
            canonical_item_id=canonical_item_id,
        )
        db.add(catalog)
        await db.flush()
        if updated_at is not None:
            catalog.updated_at = updated_at
            await db.flush()
    return catalog


async def _purchase_request(  # noqa: PLR0913 -- every keyword is a distinct request field
    client: httpx.AsyncClient,
    headers: dict[str, str],
    *,
    canonical_item_id: str,
    quantity: str = "1000",
    unit: str = "each",
    needed_by: str | None = None,
    notes: str | None = None,
) -> dict[str, object]:
    body: dict[str, object] = {
        "lines": [
            {
                "canonical_item_id": canonical_item_id,
                "description": "Nitrile gloves, medium",
                "quantity": quantity,
                "unit": unit,
            }
        ]
    }
    if needed_by is not None:
        body["needed_by"] = needed_by
    if notes is not None:
        body["notes"] = notes
    response = await client.post("/purchase-requests", headers=headers, json=body)
    assert response.status_code == 201
    return cast("dict[str, object]", response.json())


@pytest.mark.asyncio
async def test_creates_rfq_and_lines_from_request(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers)
    request = await _purchase_request(
        client, headers, canonical_item_id=cast("str", item["id"]), needed_by="2026-12-01"
    )

    response = await client.post(
        f"/purchase-requests/{request['id']}/rfq", headers=headers, json={}
    )

    assert response.status_code == 201
    body = response.json()
    assert body["purchase_request_id"] == request["id"]
    assert body["status"] == "draft"
    assert body["due_at"] == "2026-12-01"
    assert len(body["lines"]) == 1
    assert body["lines"][0]["canonical_item_id"] == item["id"]
    assert body["lines"][0]["quantity"] == "1000.000000"
    assert body["lines"][0]["unit"] == "each"


@pytest.mark.asyncio
async def test_supplier_selection_from_catalog_history(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "selection")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers)
    item_id = UUID(cast("str", item["id"]))

    active = await _supplier_with_contact(db, tenant.id, "Active Supplier", "sales@active.example")
    await _catalog_item(db, tenant.id, active.id, item_id)

    stale = await _supplier_with_contact(db, tenant.id, "Stale Supplier", "sales@stale.example")
    await _catalog_item(
        db,
        tenant.id,
        stale.id,
        item_id,
        updated_at=datetime.now(UTC) - timedelta(days=900),
    )

    buyer_pick = await _supplier_with_contact(
        db, tenant.id, "Buyer Picked Supplier", "sales@buyerpick.example"
    )

    request = await _purchase_request(client, headers, canonical_item_id=cast("str", item["id"]))

    response = await client.post(
        f"/purchase-requests/{request['id']}/rfq",
        headers=headers,
        json={"supplier_ids": [str(buyer_pick.id)]},
    )
    assert response.status_code == 201
    rfq_id = response.json()["id"]

    drafts = await client.get(f"/rfqs/{rfq_id}/drafts", headers=headers)
    assert drafts.status_code == 200
    supplier_ids = {draft["supplier_id"] for draft in drafts.json()}
    assert supplier_ids == {str(active.id), str(buyer_pick.id)}
    assert str(stale.id) not in supplier_ids


@pytest.mark.asyncio
async def test_draft_per_supplier_with_mailto_and_reference_token(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "draft")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers)
    item_id = UUID(cast("str", item["id"]))
    supplier = await _supplier_with_contact(
        db, tenant.id, "Apex Packaging Co", "j.moreno@apex.example"
    )
    await _catalog_item(db, tenant.id, supplier.id, item_id)
    request = await _purchase_request(client, headers, canonical_item_id=cast("str", item["id"]))

    created = await client.post(f"/purchase-requests/{request['id']}/rfq", headers=headers, json={})
    assert created.status_code == 201
    rfq_id = created.json()["id"]

    drafts = await client.get(f"/rfqs/{rfq_id}/drafts", headers=headers)
    assert drafts.status_code == 200
    items = drafts.json()
    assert len(items) == 1
    draft = items[0]
    reference = f"RFQ-{UUID(rfq_id).hex[:8]}"

    assert draft["supplier_id"] == str(supplier.id)
    assert draft["status"] == "draft"
    assert draft["to"] == "j.moreno@apex.example"
    assert draft["subject"] == f"RFQ {reference} from {tenant.name}"
    assert reference in draft["body"]
    assert draft["mailto_url"] is not None
    assert draft["mailto_url"].startswith("mailto:j.moreno@apex.example?")


@pytest.mark.asyncio
async def test_template_asks_for_every_normalization_field(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "fields")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers)
    item_id = UUID(cast("str", item["id"]))
    supplier = await _supplier_with_contact(
        db, tenant.id, "Meridian Supplies", "quotes@meridian.example"
    )
    await _catalog_item(db, tenant.id, supplier.id, item_id)
    request = await _purchase_request(client, headers, canonical_item_id=cast("str", item["id"]))

    created = await client.post(f"/purchase-requests/{request['id']}/rfq", headers=headers, json={})
    rfq_id = created.json()["id"]

    drafts = await client.get(f"/rfqs/{rfq_id}/drafts", headers=headers)
    body = drafts.json()[0]["body"]

    for field in (
        "unit price",
        "pack",
        "tax treatment",
        "currency",
        "incoterm",
        "payment terms",
        "validity",
    ):
        assert field in body, f"template body is missing {field!r}"


@pytest.mark.asyncio
async def test_model_wording_cannot_introduce_numbers(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "wording")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers)
    item_id = UUID(cast("str", item["id"]))
    supplier = await _supplier_with_contact(
        db, tenant.id, "Crestline Distribution", "sales@crestline.example"
    )
    await _catalog_item(db, tenant.id, supplier.id, item_id)
    request = await _purchase_request(client, headers, canonical_item_id=cast("str", item["id"]))

    response = await client.post(
        f"/purchase-requests/{request['id']}/rfq",
        headers=headers,
        json={"notes": "Please ask for a rush turnaround."},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "rfq_wording_invented_number"


@pytest.mark.asyncio
async def test_mark_sent_writes_audit_and_status(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "mark-sent")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers)
    item_id = UUID(cast("str", item["id"]))
    supplier = await _supplier_with_contact(
        db, tenant.id, "Nordic Labels AB", "order@nordic.example"
    )
    await _catalog_item(db, tenant.id, supplier.id, item_id)
    request = await _purchase_request(client, headers, canonical_item_id=cast("str", item["id"]))
    created = await client.post(f"/purchase-requests/{request['id']}/rfq", headers=headers, json={})
    rfq_id = created.json()["id"]
    assert created.json()["status"] == "draft"

    response = await client.post(f"/rfqs/{rfq_id}/mark-sent", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "sent"
    assert body["sent_at"] is not None

    async with with_tenant(db, tenant.id):
        audit_row = await db.scalar(
            select(AuditLog).where(
                AuditLog.action == "rfq.mark_sent",
                AuditLog.entity_id == UUID(rfq_id),
            )
        )
    assert audit_row is not None


@pytest.mark.asyncio
async def test_long_body_returns_text_not_mailto(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "long-body")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers, name="Corrugated box 400x300x300 SW")
    item_id = UUID(cast("str", item["id"]))
    supplier = await _supplier_with_contact(
        db, tenant.id, "Bluepeak Logistics", "ops@bluepeak.example"
    )
    await _catalog_item(db, tenant.id, supplier.id, item_id)

    body: dict[str, object] = {
        "lines": [
            {
                "canonical_item_id": str(item_id),
                "description": f"line {n}",
                "quantity": "10",
                "unit": "each",
            }
            for n in range(120)
        ]
    }
    request = (await client.post("/purchase-requests", headers=headers, json=body)).json()

    created = await client.post(f"/purchase-requests/{request['id']}/rfq", headers=headers, json={})
    assert created.status_code == 201
    rfq_id = created.json()["id"]

    drafts = await client.get(f"/rfqs/{rfq_id}/drafts", headers=headers)
    draft = drafts.json()[0]
    assert len(draft["body"]) > 2000
    assert draft["mailto_url"] is None
