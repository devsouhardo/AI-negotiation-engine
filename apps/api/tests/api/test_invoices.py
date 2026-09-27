"""Invoice and invoice-line API tests."""

from collections.abc import AsyncIterator, Callable
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.site import Site
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import create_probe_role, drop_probe_role, probe_url


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings, engine: AsyncEngine) -> AsyncIterator[None]:
    """Use an ordinary role for the cross-tenant RLS proof."""

    del engine
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for invoice RLS tests")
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
        pytest.skip("DATABASE_URL_TEST is required for invoice RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID) -> Tenant:
    """Create a tenant using the shared fixture transaction."""

    tenant = Tenant(
        id=tenant_id,
        name=f"Invoice {label}",
        slug=f"invoice-{label}",
        auth_org_id=f"org-invoice-{label}",
        ingest_key=f"invoice-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


async def _supplier(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    name: str = "Apex Packaging",
) -> dict[str, object]:
    response = await client.post("/suppliers", headers=headers, json={"name": name})
    assert response.status_code == 201
    return cast("dict[str, object]", response.json())


async def _invoice(  # noqa: PLR0913 -- test helper exposes the request shape
    client: httpx.AsyncClient,
    headers: dict[str, str],
    supplier_id: str,
    *,
    invoice_number: str = "INV-8812",
    issued_at: str = "2026-09-01",
    lines: list[dict[str, object]] | None = None,
) -> httpx.Response:
    payload = {
        "supplier_id": supplier_id,
        "invoice_number": invoice_number,
        "issued_at": issued_at,
        "currency": "USD",
        "lines": lines
        if lines is not None
        else [
            {
                "line_no": 1,
                "description": "Nitrile gloves",
                "quantity": "1200",
                "unit": "box",
                "unit_price": "48.00",
                "line_type": "goods",
            }
        ],
    }
    return await client.post("/invoices", headers=headers, json=payload)


@pytest.mark.asyncio
async def test_create_invoice_with_lines_201(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)

    response = await _invoice(client, headers, str(supplier["id"]))

    assert response.status_code == 201
    body = response.json()
    assert body["invoice_number"] == "INV-8812"
    assert body["currency"] == "USD"
    assert len(body["lines"]) == 1
    assert body["lines"][0]["quantity"] == "1200.000000"
    assert body["lines"][0]["unit_price"] == "48.000000"
    assert body["lines"][0]["line_type"] == "goods"
    async with with_tenant(db, tenant.id):
        default_site_id = await db.scalar(
            select(Site.id).where(Site.tenant_id == tenant.id, Site.is_default.is_(True))
        )
    assert default_site_id is not None
    assert body["lines"][0]["site_id"] == str(default_site_id)


@pytest.mark.asyncio
async def test_duplicate_invoice_number_same_supplier_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "duplicate", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)

    first = await _invoice(client, headers, str(supplier["id"]))
    second = await _invoice(client, headers, str(supplier["id"]))

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["type"] == "invoice_exists"
    assert first.json()["id"] in second.json()["detail"]


@pytest.mark.asyncio
async def test_same_invoice_number_other_supplier_ok(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "other-supplier", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    first_supplier = await _supplier(client, headers, "Apex Packaging")
    second_supplier = await _supplier(client, headers, "Meridian Foods")

    first = await _invoice(client, headers, str(first_supplier["id"]))
    second = await _invoice(client, headers, str(second_supplier["id"]))

    assert first.status_code == 201
    assert second.status_code == 201


@pytest.mark.asyncio
async def test_discount_line_positive_price_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "discount-positive", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)

    response = await _invoice(
        client,
        headers,
        str(supplier["id"]),
        lines=[
            {
                "line_no": 1,
                "description": "Discount",
                "quantity": "1",
                "unit": "each",
                "unit_price": "1.00",
                "line_type": "discount",
            }
        ],
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_discount_line_negative_price_ok(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "discount-negative", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)

    response = await _invoice(
        client,
        headers,
        str(supplier["id"]),
        lines=[
            {
                "line_no": 1,
                "description": "Discount",
                "quantity": "1",
                "unit": "each",
                "unit_price": "-1.00",
                "line_type": "discount",
            }
        ],
    )

    assert response.status_code == 201
    assert response.json()["lines"][0]["unit_price"] == "-1.000000"


@pytest.mark.asyncio
async def test_db_check_rejects_positive_discount(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "db-check", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)
    invoice = await _invoice(client, headers, str(supplier["id"]))
    invoice_id = UUID(invoice.json()["id"])

    with pytest.raises(IntegrityError):
        async with with_tenant(db, tenant.id):
            await db.execute(
                text(
                    "INSERT INTO invoice_line "
                    "(id, tenant_id, invoice_id, line_no, description, quantity, unit, "
                    "unit_price, line_type) "
                    "VALUES (:id, :tenant_id, :invoice_id, 2, 'Discount', 1, 'each', "
                    "1, 'discount')"
                ),
                {
                    "id": uuid4(),
                    "tenant_id": tenant.id,
                    "invoice_id": invoice_id,
                },
            )
            await db.flush()


@pytest.mark.asyncio
async def test_empty_lines_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "empty-lines", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)

    response = await _invoice(client, headers, str(supplier["id"]), lines=[])

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_patch_paid_at_before_issued_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "patch-before-issued", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)
    invoice = await _invoice(client, headers, str(supplier["id"]))

    response = await client.patch(
        f"/invoices/{invoice.json()['id']}",
        headers=headers,
        json={"paid_at": "2026-08-31"},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_patch_paid_at_sets_and_audits(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "patch-paid", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)
    invoice = await _invoice(client, headers, str(supplier["id"]))
    invoice_id = UUID(invoice.json()["id"])

    response = await client.patch(
        f"/invoices/{invoice_id}",
        headers=headers,
        json={"paid_at": "2026-09-05"},
    )

    assert response.status_code == 200
    assert response.json()["paid_at"] == "2026-09-05"
    async with with_tenant(db, tenant.id):
        audit = await db.scalar(
            select(AuditLog).where(
                AuditLog.action == "invoice.paid", AuditLog.entity_id == invoice_id
            )
        )
    assert audit is not None
    assert audit.before is not None and audit.before["paid_at"] is None
    assert audit.after is not None and audit.after["paid_at"] == "2026-09-05"


@pytest.mark.asyncio
async def test_list_paid_filter(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "list-paid", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)
    unpaid = await _invoice(client, headers, str(supplier["id"]), invoice_number="INV-UNPAID")
    paid = await _invoice(client, headers, str(supplier["id"]), invoice_number="INV-PAID")
    await client.patch(
        f"/invoices/{paid.json()['id']}", headers=headers, json={"paid_at": "2026-09-05"}
    )

    response = await client.get("/invoices?paid=false", headers=headers)

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [unpaid.json()["id"]]


@pytest.mark.asyncio
async def test_line_type_unknown_value_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "unknown-line-type", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)

    response = await _invoice(
        client,
        headers,
        str(supplier["id"]),
        lines=[
            {
                "line_no": 1,
                "description": "Shipping",
                "quantity": "1",
                "unit": "each",
                "unit_price": "1.00",
                "line_type": "shipping",
            }
        ],
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_cross_tenant_get_404(
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    token = uuid4().hex[:10]
    tenant_a = Tenant.new(
        f"Invoice Cross A {token}",
        f"org-invoice-cross-a-{token}",
        slug=f"invoice-cross-a-{token}",
    )
    tenant_b = Tenant.new(
        f"Invoice Cross B {token}",
        f"org-invoice-cross-b-{token}",
        slug=f"invoice-cross-b-{token}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add_all((tenant_a, tenant_b))
        await admin.commit()

    headers_a = auth_headers(tenant_a.id, "buyer", org_id=tenant_a.auth_org_id)
    headers_b = auth_headers(tenant_b.id, "buyer", org_id=tenant_b.auth_org_id)
    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = app.dependency_overrides[get_session]
        app.dependency_overrides[get_session] = lambda: probe
        try:
            supplier = await _supplier(client, headers_a, "Cross Tenant Supplier")
            invoice = await _invoice(client, headers_a, str(supplier["id"]))
            response = await client.get(f"/invoices/{invoice.json()['id']}", headers=headers_b)
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


COVERS = [
    "GET /invoices",
    "GET /invoices/{invoice_id}",
    "PATCH /invoices/{invoice_id}",
    "POST /invoices",
    "POST /suppliers",
]
