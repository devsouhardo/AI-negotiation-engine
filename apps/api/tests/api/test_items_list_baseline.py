"""The items list carries each item's baseline, source, supplier and supplier count (#641)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import httpx
from app.db.tenant import with_tenant
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem, CatalogItem
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from sqlalchemy.ext.asyncio import AsyncSession

COVERS = ["GET /items"]


async def test_items_list_returns_baseline_and_supplier_count(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = Tenant.new("Items baseline", f"items-baseline-{uuid4().hex[:10]}")
    db.add(tenant)
    await db.commit()
    issued = datetime.now(UTC) - timedelta(days=30)

    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(tenant_id=tenant.id, name="Gloves Co", normalized_name="gloves co")
        other = Supplier.new(tenant_id=tenant.id, name="Other Co", normalized_name="other co")
        db.add_all([supplier, other])
        await db.flush()
        gloves = CanonicalItem.new(tenant_id=tenant.id, name="Gloves", base_unit="each")
        gloves.declared_annual_volume = Decimal("12000")
        bare = CanonicalItem.new(tenant_id=tenant.id, name="Napkins", base_unit="each")
        db.add_all([gloves, bare])
        await db.flush()
        db.add(
            CatalogItem.new(
                tenant_id=tenant.id,
                supplier_id=other.id,
                supplier_sku=None,
                description="Nitrile gloves",
                canonical_item_id=gloves.id,
            )
        )
        invoice = Invoice.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            invoice_number="INV-8812",
            issued_at=issued.date(),
            currency="USD",
        )
        invoice.paid_at = issued.date()
        db.add(invoice)
        await db.flush()
        line = InvoiceLine.new(
            tenant_id=tenant.id,
            invoice_id=invoice.id,
            line_no=1,
            description="Gloves",
            quantity=Decimal("100"),
            unit="each",
            unit_price=Decimal("0.12"),
        )
        db.add(line)
        await db.flush()
        observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=gloves.id,
            supplier_id=supplier.id,
            source_type=SourceType.INVOICE,
            source_id=line.id,
            observed_at=issued,
            quoted_price=Decimal("0.12"),
            quoted_unit="each",
            quantity=Decimal("100"),
            currency="USD",
        )
        observation.normalized_unit_price = Decimal("0.12")
        observation.normalization_status = NormalizationStatus.NORMALIZED.value
        db.add(observation)
        await db.commit()

    response = await client.get(
        "/items", headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    )

    assert response.status_code == 200
    rows = {row["name"]: row for row in response.json()["items"]}
    gloves_row = rows["Gloves"]
    assert Decimal(gloves_row["baseline"]["price"]) == Decimal("0.12")
    assert gloves_row["baseline"]["currency"] == "USD"
    assert gloves_row["baseline"]["source"] == "invoice"
    assert gloves_row["baseline"]["source_reference"] == "INV-8812"
    assert gloves_row["baseline"]["supplier_name"] == "Gloves Co"
    assert Decimal(gloves_row["declared_annual_volume"]) == Decimal("12000")
    assert gloves_row["supplier_count"] == 2
    assert rows["Napkins"]["baseline"] is None
    assert rows["Napkins"]["baseline_reason"]
    assert rows["Napkins"]["supplier_count"] == 0
