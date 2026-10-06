"""Supplier-quote and quote-line API tests."""

import importlib
from collections.abc import AsyncIterator, Callable
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.models.site import Site
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import create_probe_role, drop_probe_role, probe_url


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings) -> AsyncIterator[None]:
    """Use an ordinary role for the endpoint's cross-tenant isolation proof."""

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for supplier-quote RLS tests")
    await create_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))
    try:
        yield
    finally:
        await drop_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))


@pytest.fixture
async def probe_engine(settings: Settings, _probe_role: None) -> AsyncIterator[AsyncEngine]:
    """Connect as NOSUPERUSER/NOBYPASSRLS for the isolation proof."""

    del _probe_role
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for supplier-quote RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID = TenantIds.first) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Quote {label}",
        slug=f"quote-{label}",
        auth_org_id=f"org-quote-{label}",
        ingest_key=f"quote-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


async def _supplier(
    client: httpx.AsyncClient, headers: dict[str, str], name: str
) -> dict[str, object]:
    response = await client.post("/suppliers", headers=headers, json={"name": name})
    assert response.status_code == 201
    return cast("dict[str, object]", response.json())


async def _canonical_item(
    client: httpx.AsyncClient, headers: dict[str, str], name: str = "Nitrile Gloves"
) -> dict[str, object]:
    response = await client.post(
        "/items", headers=headers, json={"name": name, "base_unit": "each"}
    )
    assert response.status_code == 201
    return cast("dict[str, object]", response.json())


async def _rfq_with_line(  # noqa: PLR0913 -- test helper mirrors the RFQ-with-line payload
    client: httpx.AsyncClient,
    headers: dict[str, str],
    canonical_item_id: str,
    *,
    title: str = "Gloves RFQ",
    quantity: str = "50000",
    unit: str = "each",
) -> dict[str, object]:
    response = await client.post(
        "/rfqs",
        headers=headers,
        json={
            "title": title,
            "lines": [
                {
                    "line_no": 1,
                    "canonical_item_id": canonical_item_id,
                    "quantity": quantity,
                    "unit": unit,
                }
            ],
        },
    )
    assert response.status_code == 201
    return cast("dict[str, object]", response.json())


def _first_line_id(rfq: dict[str, object]) -> str:
    lines = cast("list[dict[str, object]]", rfq["lines"])
    return cast("str", lines[0]["id"])


@pytest.mark.asyncio
async def test_create_meridian_quote_all_fields_round_trip(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "meridian")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers)
    rfq = await _rfq_with_line(client, headers, cast("str", item["id"]))
    supplier = await _supplier(client, headers, "Meridian Foods")
    rfq_line_id = _first_line_id(rfq)
    site = Site.new(tenant_id=tenant.id, name="Meridian HQ", country="US")
    async with with_tenant(db, tenant.id):
        db.add(site)
        await db.flush()
    site_id = str(site.id)
    evidence_document_id = str(uuid4())

    response = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "rfq_id": rfq["id"],
            "quoted_at": "2026-01-10",
            "valid_until": "2026-02-10",
            "currency": "usd",
            "lines": [
                {
                    "line_no": 1,
                    "line_type": "goods",
                    "rfq_line_id": rfq_line_id,
                    "supplier_description": "Nitrile Exam Gloves, Sold Each",
                    "supplier_sku": "MER-GLV-EA",
                    "canonical_item_id": item["id"],
                    "quoted_price": "0.55",
                    "quoted_unit": "each",
                    "quantity": "50000",
                    "min_quantity": "1000",
                    "currency": "usd",
                    "tax_included": False,
                    "tax_rate": "0.2",
                    "freight_amount": "30.00",
                    "discount_amount": "0",
                    "discount_pct": "0",
                    "incoterm": "EXW",
                    "payment_terms": "Net 30",
                    "site_id": site_id,
                    "effective_date": "2026-01-15",
                    "evidence_document_id": evidence_document_id,
                    "evidence_page": 3,
                    "evidence_span": "USD 0.55 each, EXW, freight USD 30.00 per order",
                    "evidence_offsets": {"start": 120, "end": 172},
                    "extraction_confidence": "0.930",
                }
            ],
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["currency"] == "USD"
    line = body["lines"][0]
    assert line["rfq_line_id"] == rfq_line_id
    assert line["line_type"] == "goods"
    assert line["supplier_description"] == "Nitrile Exam Gloves, Sold Each"
    assert line["supplier_sku"] == "MER-GLV-EA"
    assert line["canonical_item_id"] == item["id"]
    assert line["quoted_price"] == "0.550000"
    assert line["quoted_unit"] == "each"
    assert line["pack_name"] is None
    assert line["pack_qty_claimed"] is None
    assert line["item_pack_id"] is None
    assert line["quantity"] == "50000.000000"
    assert line["min_quantity"] == "1000.000000"
    assert line["currency"] == "USD"
    assert line["tax_included"] is False
    assert line["tax_rate"] == "0.2000"
    assert line["freight_amount"] == "30.000000"
    assert line["discount_amount"] == "0.000000"
    assert line["discount_pct"] == "0.0000"
    assert line["incoterm"] == "EXW"
    assert line["payment_terms"] == "Net 30"
    assert line["site_id"] == site_id
    assert line["effective_date"] == "2026-01-15"
    assert line["evidence_document_id"] == evidence_document_id
    assert line["evidence_page"] == 3
    assert line["evidence_span"] == "USD 0.55 each, EXW, freight USD 30.00 per order"
    assert line["evidence_offsets"] == {"start": 120, "end": 172}
    assert line["extraction_confidence"] == "0.930"


@pytest.mark.asyncio
async def test_create_crestline_quote_unresolved_pack(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "crestline")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Crestline Industrial")

    response = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "quoted_at": "2026-01-12",
            "currency": "USD",
            "lines": [
                {
                    "line_no": 1,
                    "line_type": "goods",
                    "supplier_description": "Nitrile Gloves, Case",
                    "quoted_price": "470.00",
                    "quoted_unit": "case",
                    "pack_name": "case",
                    "currency": "USD",
                }
            ],
        },
    )

    assert response.status_code == 201
    line = response.json()["lines"][0]
    assert line["pack_name"] == "case"
    assert line["item_pack_id"] is None
    assert line["pack_qty_claimed"] is None


@pytest.mark.asyncio
async def test_create_quote_assigns_default_site_to_line_without_site(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "default-site")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Default Site Supplier")

    response = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "quoted_at": "2026-01-12",
            "currency": "USD",
            "lines": [
                {
                    "line_no": 1,
                    "line_type": "goods",
                    "supplier_description": "Nitrile Gloves, Case",
                    "quoted_price": "470.00",
                    "quoted_unit": "case",
                    "currency": "USD",
                }
            ],
        },
    )

    assert response.status_code == 201
    async with with_tenant(db, tenant.id):
        default_site_id = await db.scalar(
            select(Site.id).where(Site.tenant_id == tenant.id, Site.is_default.is_(True))
        )
    assert default_site_id is not None
    assert response.json()["lines"][0]["site_id"] == str(default_site_id)


@pytest.mark.asyncio
async def test_duplicate_reference_same_supplier_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "dup-ref")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Apex Packaging")
    payload = {
        "supplier_id": supplier["id"],
        "reference": "SQ-2031-B",
        "quoted_at": "2026-01-10",
        "currency": "USD",
    }

    first = await client.post("/quotes", headers=headers, json=payload)
    second = await client.post("/quotes", headers=headers, json=payload)

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["type"] == "quote_exists"


def _priced_line(line_type: str, quoted_price: str) -> dict[str, object]:
    return {
        "line_no": 1,
        "line_type": line_type,
        "supplier_description": "Hand sanitizer 5L",
        "quoted_price": quoted_price,
        "quoted_unit": "L",
        "currency": "USD",
        "tax_included": False,
        "incoterm": "DAP",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("quoted_price", ["-1.00", "0"])
async def test_negative_quoted_price_is_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    quoted_price: str,
) -> None:
    tenant = await _tenant(db, "non-positive")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Bluepeak Logistics")

    response = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "quoted_at": "2026-10-06",
            "currency": "USD",
            "lines": [_priced_line("goods", quoted_price)],
        },
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_discount_line_keeps_negative_price(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "discount-line")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Bluepeak Logistics")

    response = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "quoted_at": "2026-10-06",
            "currency": "USD",
            "lines": [_priced_line("discount", "-1.00")],
        },
    )

    assert response.status_code == 201


@pytest.mark.asyncio
async def test_migration_unresolves_existing_non_positive_prices(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unresolve = importlib.import_module(
        "app.migrations.versions.20261007_0622_unresolve_non_positive_prices"
    )
    tenant = await _tenant(db, "backfill")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Bluepeak Logistics")
    created = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "quoted_at": "2026-10-06",
            "currency": "USD",
            "lines": [_priced_line("goods", "1.00")],
        },
    )
    line_id = UUID(created.json()["lines"][0]["id"])
    monkeypatch.setenv("ALLOW_UNSCOPED", "1")
    # The state a pre-#622 normalize run left behind.
    await db.execute(
        text(
            "UPDATE quote_line SET normalization_status = 'normalized', "
            "normalized_unit_price = -1, confidence = 'verified' WHERE id = :id"
        ),
        {"id": line_id},
    )

    await db.execute(text(unresolve._UNRESOLVE.format(table="quote_line")))

    row = (
        await db.execute(
            text(
                "SELECT normalization_status, normalized_unit_price, unresolved_reasons "
                "FROM quote_line WHERE id = :id"
            ),
            {"id": line_id},
        )
    ).one()
    assert tuple(row) == ("unresolved", None, ["non_positive_price"])


@pytest.mark.asyncio
async def test_rfq_line_from_other_rfq_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "mismatch")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers)
    rfq_one = await _rfq_with_line(client, headers, cast("str", item["id"]), title="RFQ One")
    rfq_two = await _rfq_with_line(client, headers, cast("str", item["id"]), title="RFQ Two")
    supplier = await _supplier(client, headers, "Delta Supply")

    response = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "rfq_id": rfq_one["id"],
            "quoted_at": "2026-01-10",
            "currency": "USD",
            "lines": [
                {
                    "line_no": 1,
                    "line_type": "goods",
                    "rfq_line_id": _first_line_id(rfq_two),
                    "supplier_description": "Nitrile Gloves",
                    "quoted_price": "42.50",
                    "quoted_unit": "box",
                    "currency": "EUR",
                }
            ],
        },
    )

    assert response.status_code == 422
    assert response.json()["type"] == "rfq_line_mismatch"


@pytest.mark.asyncio
async def test_tax_rate_over_one_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "tax-rate")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Meridian Foods")

    response = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "quoted_at": "2026-01-10",
            "currency": "USD",
            "lines": [
                {
                    "line_no": 1,
                    "line_type": "goods",
                    "supplier_description": "Nitrile Gloves",
                    "quoted_price": "0.55",
                    "quoted_unit": "each",
                    "currency": "USD",
                    "tax_rate": "1.5",
                }
            ],
        },
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_evidence_page_zero_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "evidence-page")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Crestline Industrial")

    response = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "quoted_at": "2026-01-10",
            "currency": "USD",
            "lines": [
                {
                    "line_no": 1,
                    "line_type": "goods",
                    "supplier_description": "Nitrile Gloves",
                    "quoted_price": "470.00",
                    "quoted_unit": "case",
                    "currency": "USD",
                    "evidence_page": 0,
                }
            ],
        },
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_list_by_rfq_returns_four_quotes(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "gloves-rfq")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers)
    rfq = await _rfq_with_line(client, headers, cast("str", item["id"]))
    rfq_line_id = _first_line_id(rfq)

    apex_supplier = await _supplier(client, headers, "Apex Packaging")
    apex = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": apex_supplier["id"],
            "rfq_id": rfq["id"],
            "quoted_at": "2026-01-08",
            "currency": "USD",
            "lines": [
                {
                    "line_no": 1,
                    "line_type": "goods",
                    "rfq_line_id": rfq_line_id,
                    "supplier_description": "Nitrile Gloves, Box of 100",
                    "quoted_price": "48.00",
                    "quoted_unit": "box",
                    "pack_name": "box",
                    "pack_qty_claimed": "100",
                    "min_quantity": "1000",
                    "currency": "USD",
                    "tax_included": True,
                    "incoterm": "DAP",
                }
            ],
        },
    )

    meridian_supplier = await _supplier(client, headers, "Meridian Foods")
    meridian = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": meridian_supplier["id"],
            "rfq_id": rfq["id"],
            "quoted_at": "2026-01-09",
            "currency": "USD",
            "lines": [
                {
                    "line_no": 1,
                    "line_type": "goods",
                    "rfq_line_id": rfq_line_id,
                    "supplier_description": "Nitrile Gloves, Sold Each",
                    "quoted_price": "0.55",
                    "quoted_unit": "each",
                    "currency": "USD",
                    "tax_included": False,
                    "tax_rate": "0.2",
                    "freight_amount": "30.00",
                    "incoterm": "EXW",
                }
            ],
        },
    )

    crestline_supplier = await _supplier(client, headers, "Crestline Industrial")
    crestline = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": crestline_supplier["id"],
            "rfq_id": rfq["id"],
            "quoted_at": "2026-01-10",
            "currency": "USD",
            "lines": [
                {
                    "line_no": 1,
                    "line_type": "goods",
                    "rfq_line_id": rfq_line_id,
                    "supplier_description": "Nitrile Gloves, Case",
                    "quoted_price": "470.00",
                    "quoted_unit": "case",
                    "pack_name": "case",
                    "currency": "USD",
                }
            ],
        },
    )

    delta_supplier = await _supplier(client, headers, "Delta Supply")
    delta = await client.post(
        "/quotes",
        headers=headers,
        json={
            "supplier_id": delta_supplier["id"],
            "rfq_id": rfq["id"],
            "quoted_at": "2026-01-11",
            "currency": "EUR",
            "lines": [
                {
                    "line_no": 1,
                    "line_type": "goods",
                    "rfq_line_id": rfq_line_id,
                    "supplier_description": "Nitrile Gloves, Box of 100",
                    "quoted_price": "42.50",
                    "quoted_unit": "box",
                    "pack_name": "box",
                    "pack_qty_claimed": "100",
                    "min_quantity": "50000",
                    "currency": "EUR",
                }
            ],
        },
    )

    assert apex.status_code == 201
    assert meridian.status_code == 201
    assert crestline.status_code == 201
    assert delta.status_code == 201

    response = await client.get(f"/quotes?rfq_id={rfq['id']}", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 4
    assert {item["id"] for item in body["items"]} == {
        apex.json()["id"],
        meridian.json()["id"],
        crestline.json()["id"],
        delta.json()["id"],
    }


@pytest.mark.asyncio
async def test_patch_status_only_extra_forbidden_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "patch-status")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Apex Packaging")
    quote = await client.post(
        "/quotes",
        headers=headers,
        json={"supplier_id": supplier["id"], "quoted_at": "2026-01-10", "currency": "USD"},
    )
    quote_id = quote.json()["id"]

    good = await client.patch(f"/quotes/{quote_id}", headers=headers, json={"status": "extracted"})
    forbidden = await client.patch(
        f"/quotes/{quote_id}",
        headers=headers,
        json={"status": "extracted", "reference": "SQ-9"},
    )

    assert good.status_code == 200
    assert good.json()["status"] == "extracted"
    assert forbidden.status_code == 422
    assert forbidden.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_cross_tenant_quote_404(
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    token = uuid4().hex[:10]
    tenant_a = Tenant.new(
        f"Quote Cross A {token}",
        f"org-quote-cross-a-{token}",
        slug=f"quote-cross-a-{token}",
    )
    tenant_b = Tenant.new(
        f"Quote Cross B {token}",
        f"org-quote-cross-b-{token}",
        slug=f"quote-cross-b-{token}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add_all((tenant_a, tenant_b))
        await admin.commit()

    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = app.dependency_overrides[get_session]
        app.dependency_overrides[get_session] = lambda: probe
        try:
            headers_a = auth_headers(tenant_a.id, "admin", org_id=tenant_a.auth_org_id)
            supplier = await _supplier(client, headers_a, "Apex Packaging")
            created = await client.post(
                "/quotes",
                headers=headers_a,
                json={
                    "supplier_id": supplier["id"],
                    "quoted_at": "2026-01-10",
                    "currency": "USD",
                },
            )
            response = await client.get(
                f"/quotes/{created.json()['id']}",
                headers=auth_headers(tenant_b.id, "admin", org_id=tenant_b.auth_org_id),
            )
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


COVERS = [
    "GET /quotes",
    "GET /quotes/{quote_id}",
    "PATCH /quotes/{quote_id}",
    "POST /items",
    "POST /quotes",
    "POST /rfqs",
    "POST /suppliers",
]
