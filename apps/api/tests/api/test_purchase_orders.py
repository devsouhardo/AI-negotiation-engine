"""Purchase order API tests."""

from collections.abc import AsyncIterator, Callable
from datetime import date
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
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import create_probe_role, drop_probe_role, probe_url


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings, engine: AsyncEngine) -> AsyncIterator[None]:
    """Use an ordinary role so purchase-order tests prove RLS isolation."""

    del engine
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for purchase-order RLS tests")
    await create_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))
    try:
        yield
    finally:
        await drop_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))


@pytest.fixture
async def probe_engine(settings: Settings, _probe_role: None) -> AsyncIterator[AsyncEngine]:
    """Connect as NOSUPERUSER/NOBYPASSRLS for the isolation proofs."""

    del _probe_role
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for purchase-order RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Purchase order {label}",
        slug=f"purchase-order-{label}",
        auth_org_id=f"org-purchase-order-{label}",
        ingest_key=f"purchase-order-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


async def _committed_tenants(engine: AsyncEngine, label: str) -> tuple[Tenant, Tenant]:
    """Commit tenants on an admin connection so the probe can see them."""

    token = uuid4().hex[:10]
    first = Tenant.new(
        f"Purchase order {label} A {token}",
        f"org-purchase-order-{label}-a-{token}",
        slug=f"purchase-order-{label}-a-{token}",
    )
    second = Tenant.new(
        f"Purchase order {label} B {token}",
        f"org-purchase-order-{label}-b-{token}",
        slug=f"purchase-order-{label}-b-{token}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add_all((first, second))
        await admin.commit()
    return first, second


async def _supplier(client: httpx.AsyncClient, headers: dict[str, str], name: str) -> str:
    response = await client.post("/suppliers", headers=headers, json={"name": name})
    assert response.status_code == 201
    return cast("str", response.json()["id"])


def _order_payload(supplier_id: str, *, po_number: str = "PO-1001") -> dict[str, object]:
    return {
        "supplier_id": supplier_id,
        "po_number": po_number,
        "ordered_at": "2026-09-13",
        "currency": "USD",
        "lines": [
            {
                "description": "Nitrile gloves",
                "quantity": "100",
                "unit": "each",
                "unit_price": "1.25",
                "tax_included": False,
                "tax_rate": "0.05",
            }
        ],
    }


@pytest.mark.asyncio
async def test_create_201_with_lines(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier_id = await _supplier(client, headers, "Apex Create")

    response = await client.post(
        "/purchase-orders", headers=headers, json=_order_payload(supplier_id)
    )

    assert response.status_code == 201
    body = response.json()
    assert body["po_number"] == "PO-1001"
    assert body["currency"] == "USD"
    assert body["source_hash"]
    assert body["lines"][0]["quantity"] == "100.000000"
    assert body["lines"][0]["unit_price"] == "1.250000"
    async with with_tenant(db, tenant.id):
        default_site_id = await db.scalar(
            select(Site.id).where(Site.tenant_id == tenant.id, Site.is_default.is_(True))
        )
    assert default_site_id is not None
    assert body["site_id"] == str(default_site_id)
    assert body["lines"][0]["site_id"] == str(default_site_id)


@pytest.mark.asyncio
async def test_same_po_replay_200_no_duplicate(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "replay", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier_id = await _supplier(client, headers, "Apex Replay")
    payload = _order_payload(supplier_id)

    first = await client.post("/purchase-orders", headers=headers, json=payload)
    second = await client.post("/purchase-orders", headers=headers, json=payload)

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.headers["X-Idempotent-Replay"] == "true"
    assert second.json()["id"] == first.json()["id"]
    async with with_tenant(db, tenant.id):
        audit_count = await db.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.action == "purchase_order.create",
                AuditLog.entity_id == UUID(first.json()["id"]),
            )
        )
    assert audit_count == 1


@pytest.mark.asyncio
async def test_same_po_different_content_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "different", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier_id = await _supplier(client, headers, "Apex Different")
    first_payload = _order_payload(supplier_id)
    await client.post("/purchase-orders", headers=headers, json=first_payload)
    different_payload = _order_payload(supplier_id)
    different_payload["lines"] = [
        {"description": "Nitrile gloves", "quantity": "100", "unit": "each", "unit_price": "1.26"}
    ]

    response = await client.post("/purchase-orders", headers=headers, json=different_payload)

    assert response.status_code == 409
    assert response.json()["type"] == "purchase_order_exists"
    assert response.json()["detail"] == "PO PO-1001 already exists with different content"


@pytest.mark.asyncio
async def test_po_number_unique_per_tenant_only(  # noqa: PLR0913, PLR0917 -- RLS fixture wiring
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    del db
    first_tenant, second_tenant = await _committed_tenants(engine, "unique")
    first_headers = auth_headers(first_tenant.id, "buyer", org_id=first_tenant.auth_org_id)
    second_headers = auth_headers(second_tenant.id, "buyer", org_id=second_tenant.auth_org_id)
    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = app.dependency_overrides[get_session]
        app.dependency_overrides[get_session] = lambda: probe
        try:
            first_supplier = await _supplier(client, first_headers, "Apex Tenant A")
            second_supplier = await _supplier(client, second_headers, "Apex Tenant B")
            first = await client.post(
                "/purchase-orders", headers=first_headers, json=_order_payload(first_supplier)
            )
            second = await client.post(
                "/purchase-orders", headers=second_headers, json=_order_payload(second_supplier)
            )
        finally:
            app.dependency_overrides[get_session] = original_override

    assert first.status_code == 201
    assert second.status_code == 201


@pytest.mark.asyncio
async def test_list_filter_by_supplier_and_dates(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "filters", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier_id = await _supplier(client, headers, "Apex Filters")
    payload = _order_payload(supplier_id, po_number="PO-FILTER-1001")
    await client.post("/purchase-orders", headers=headers, json=payload)
    other = _order_payload(supplier_id, po_number="PO-1002")
    other["ordered_at"] = "2026-08-01"
    await client.post("/purchase-orders", headers=headers, json=other)

    response = await client.get(
        "/purchase-orders",
        headers=headers,
        params={"supplier_id": supplier_id, "since": "2026-09-01", "until": "2026-09-30"},
    )

    assert response.status_code == 200
    assert [row["po_number"] for row in response.json()] == ["PO-FILTER-1001"]
    assert response.json()[0]["ordered_at"] == date(2026, 9, 13).isoformat()


@pytest.mark.asyncio
async def test_cross_tenant_get_404(  # noqa: PLR0913, PLR0917 -- RLS fixture wiring
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    del db
    first_tenant, second_tenant = await _committed_tenants(engine, "get")
    first_headers = auth_headers(first_tenant.id, "buyer", org_id=first_tenant.auth_org_id)
    second_headers = auth_headers(second_tenant.id, "buyer", org_id=second_tenant.auth_org_id)
    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = app.dependency_overrides[get_session]
        app.dependency_overrides[get_session] = lambda: probe
        try:
            supplier_id = await _supplier(client, first_headers, "Apex Cross Tenant")
            created = await client.post(
                "/purchase-orders", headers=first_headers, json=_order_payload(supplier_id)
            )
            response = await client.get(
                f"/purchase-orders/{created.json()['id']}", headers=second_headers
            )
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


COVERS = [
    "GET /purchase-orders",
    "GET /purchase-orders/{order_id}",
    "POST /purchase-orders",
    "POST /suppliers",
]
