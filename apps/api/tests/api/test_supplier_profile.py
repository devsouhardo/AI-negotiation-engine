"""Supplier profile API and aggregate tests."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from time import perf_counter
from uuid import uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.document import Document, DocumentKind, DocumentSource, DocumentStatus
from app.models.enums import LineType
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem, CatalogItem
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.services.supplier_profile import profile
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Supplier profile {label} {suffix}",
        auth_org_id=f"supplier-profile-{label}-{suffix}",
        slug=f"supplier-profile-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


async def _supplier(db: AsyncSession, tenant: Tenant, name: str = "Apex Packaging Co") -> Supplier:
    supplier = Supplier.new(
        tenant_id=tenant.id,
        name=name,
        normalized_name=name.casefold(),
        do_not_cite=True,
    )
    await db.commit()
    async with with_tenant(db, tenant.id):
        db.add(supplier)
        await db.flush()
    return supplier


def _invoice(  # noqa: PLR0913, PLR0917 -- fixture mirrors invoice persistence shape
    tenant: Tenant,
    supplier: Supplier,
    number: str,
    issued_at: date,
    currency: str,
    lines: list[tuple[Decimal, Decimal, LineType]],
) -> tuple[Invoice, list[InvoiceLine]]:
    invoice = Invoice.new(
        tenant_id=tenant.id,
        supplier_id=supplier.id,
        invoice_number=number,
        issued_at=issued_at,
        currency=currency,
    )
    invoice_lines = [
        InvoiceLine.new(
            tenant_id=tenant.id,
            invoice_id=invoice.id,
            line_no=index,
            description=f"Line {index}",
            quantity=quantity,
            unit="each",
            unit_price=unit_price,
            line_type=line_type,
        )
        for index, (quantity, unit_price, line_type) in enumerate(lines, start=1)
    ]
    return invoice, invoice_lines


async def _add_rows(db: AsyncSession, tenant: Tenant, *rows: object) -> None:
    async with with_tenant(db, tenant.id):
        db.add_all(list(rows))
        await db.flush()


@pytest.mark.asyncio
async def test_spend_by_currency_from_goods_and_freight_lines(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "spend")
    supplier = await _supplier(db, tenant)
    usd, usd_lines = _invoice(
        tenant,
        supplier,
        "USD-1",
        date(2026, 8, 1),
        "USD",
        [
            (Decimal("3"), Decimal("10"), LineType.GOODS),
            (Decimal("2"), Decimal("5"), LineType.FREIGHT),
            (Decimal("1"), Decimal("99"), LineType.TAX),
        ],
    )
    eur, eur_lines = _invoice(
        tenant,
        supplier,
        "EUR-1",
        date(2026, 8, 1),
        "EUR",
        [(Decimal("2"), Decimal("7"), LineType.GOODS)],
    )
    await _add_rows(db, tenant, usd, *usd_lines, eur, *eur_lines)

    response = await client.get(
        f"/suppliers/{supplier.id}/profile",
        params={"as_of": "2026-09-14"},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    body = response.json()
    assert Decimal(str(body["spend_12m"]["USD"])) == Decimal("40")
    assert Decimal(str(body["spend_12m"]["EUR"])) == Decimal("14")


@pytest.mark.asyncio
async def test_invoices_older_than_12_months_excluded(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "window")
    supplier = await _supplier(db, tenant)
    current, current_lines = _invoice(
        tenant,
        supplier,
        "CURRENT",
        date(2025, 9, 14),
        "USD",
        [(Decimal("1"), Decimal("10"), LineType.GOODS)],
    )
    old, old_lines = _invoice(
        tenant,
        supplier,
        "OLD",
        date(2024, 9, 13),
        "USD",
        [(Decimal("1"), Decimal("100"), LineType.GOODS)],
    )
    await _add_rows(db, tenant, current, *current_lines, old, *old_lines)

    response = await client.get(
        f"/suppliers/{supplier.id}/profile",
        params={"as_of": "2025-09-14"},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["invoice_count_12m"] == 1
    assert Decimal(str(body["spend_12m"]["USD"])) == Decimal("10")


@pytest.mark.asyncio
async def test_item_count_distinct_canonical(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "items")
    supplier = await _supplier(db, tenant)
    first = CanonicalItem.new(tenant_id=tenant.id, name="First", base_unit="each")
    second = CanonicalItem.new(tenant_id=tenant.id, name="Second", base_unit="each")
    await _add_rows(db, tenant, first, second)
    await _add_rows(
        db,
        tenant,
        CatalogItem.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            supplier_sku="FIRST-A",
            description="First A",
            canonical_item_id=first.id,
        ),
        CatalogItem.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            supplier_sku="FIRST-B",
            description="First B",
            canonical_item_id=first.id,
        ),
        CatalogItem.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            supplier_sku="SECOND",
            description="Second",
            canonical_item_id=second.id,
        ),
        CatalogItem.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            supplier_sku="UNMAPPED",
            description="Unmapped",
        ),
    )

    response = await client.get(
        f"/suppliers/{supplier.id}/profile",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    assert response.json()["item_count"] == 2


@pytest.mark.asyncio
async def test_contract_summary_exposes_price_cap_and_confidentiality(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "contract")
    supplier = await _supplier(db, tenant)
    contract = Contract.new(
        tenant_id=tenant.id,
        supplier_id=supplier.id,
        reference="CON-11",
        effective_at=date(2025, 10, 1),
        expires_at=date(2026, 9, 30),
    )
    cap = ContractConstraint.new(
        tenant_id=tenant.id,
        contract_id=contract.id,
        kind=ConstraintKind.PRICE_ADJUSTMENT,
        value={"index": "CPI", "cap_pct": "0.03"},
        clause_text="CPI-linked, max 3%",
    )
    confidentiality = ContractConstraint.new(
        tenant_id=tenant.id,
        contract_id=contract.id,
        kind=ConstraintKind.CONFIDENTIALITY,
        value={"pricing_confidential": True},
        clause_text="Pricing confidential",
    )
    await _add_rows(db, tenant, contract, cap, confidentiality)

    response = await client.get(
        f"/suppliers/{supplier.id}/profile",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    summary = response.json()["contracts"][0]
    assert summary["reference"] == "CON-11"
    assert summary["has_confidentiality"] is True
    assert Decimal(str(summary["price_cap_pct"])) == Decimal("0.03")


@pytest.mark.asyncio
async def test_last_document_fields(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "documents")
    supplier = await _supplier(db, tenant)
    older = Document.new(
        tenant_id=tenant.id,
        storage_key="documents/older",
        filename="older.pdf",
        mime="application/pdf",
        size=10,
        sha256="a" * 64,
        source=DocumentSource.UPLOAD,
        supplier_id=supplier.id,
        kind=DocumentKind.QUOTE,
        status=DocumentStatus.EXTRACTED,
    )
    older.created_at = datetime(2026, 8, 1, tzinfo=UTC)
    newer = Document.new(
        tenant_id=tenant.id,
        storage_key="documents/newer",
        filename="newer.pdf",
        mime="application/pdf",
        size=10,
        sha256="b" * 64,
        source=DocumentSource.EMAIL,
        supplier_id=supplier.id,
        kind=DocumentKind.INVOICE,
        status=DocumentStatus.PARSED,
    )
    newer.created_at = datetime(2026, 9, 2, tzinfo=UTC)
    await _add_rows(db, tenant, older, newer)

    response = await client.get(
        f"/suppliers/{supplier.id}/profile",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["last_document_kind"] == "invoice"
    assert body["last_document_at"].startswith("2026-09-02")


@pytest.mark.asyncio
async def test_cross_tenant_404(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant_a = await _tenant(db, "cross-a")
    tenant_b = await _tenant(db, "cross-b")
    supplier = await _supplier(db, tenant_a)

    response = await client.get(
        f"/suppliers/{supplier.id}/profile",
        headers=auth_headers(tenant_b.id, "buyer", org_id=tenant_b.auth_org_id),
    )

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


@pytest.mark.asyncio
async def test_profile_under_300ms_on_seed(
    db: AsyncSession,
) -> None:
    tenant = await _tenant(db, "performance")
    supplier = await _supplier(db, tenant)
    invoice, lines = _invoice(
        tenant,
        supplier,
        "PERF-1",
        date(2026, 9, 1),
        "USD",
        [(Decimal("100"), Decimal("12"), LineType.GOODS)],
    )
    await _add_rows(db, tenant, invoice, *lines)
    async with with_tenant(db, tenant.id):
        started = perf_counter()
        result = await profile(db, supplier.id, date(2026, 9, 14))
        elapsed = perf_counter() - started

    assert result.supplier.name == "Apex Packaging Co"
    assert elapsed < 0.3


COVERS = [
    "GET /suppliers/{supplier_id}/profile",
]
