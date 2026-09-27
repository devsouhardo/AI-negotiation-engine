"""RFQ and RFQ-line API tests."""

from collections.abc import AsyncIterator, Callable
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import create_probe_role, drop_probe_role, probe_url


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings) -> AsyncIterator[None]:
    """Use an ordinary role for the endpoint's cross-tenant isolation proof."""

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for RFQ RLS tests")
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
        pytest.skip("DATABASE_URL_TEST is required for RFQ RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID = TenantIds.first) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Rfq {label}",
        slug=f"rfq-{label}",
        auth_org_id=f"org-rfq-{label}",
        ingest_key=f"rfq-key-{label}",
    )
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


@pytest.mark.asyncio
async def test_create_rfq_with_lines_draft(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers)

    response = await client.post(
        "/rfqs",
        headers=headers,
        json={
            "title": "Q3 gloves RFQ",
            "lines": [
                {
                    "line_no": 1,
                    "canonical_item_id": item["id"],
                    "quantity": "10000",
                    "unit": "each",
                }
            ],
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "draft"
    assert body["sent_at"] is None
    assert len(body["lines"]) == 1
    assert body["lines"][0]["canonical_item_id"] == item["id"]
    assert body["lines"][0]["quantity"] == "10000.000000"


@pytest.mark.asyncio
async def test_add_line_line_no_unique_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "dup-line")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _canonical_item(client, headers)
    rfq = await client.post(
        "/rfqs",
        headers=headers,
        json={
            "title": "Duplicate line RFQ",
            "lines": [
                {
                    "line_no": 1,
                    "canonical_item_id": item["id"],
                    "quantity": "100",
                    "unit": "each",
                }
            ],
        },
    )
    rfq_id = rfq.json()["id"]

    response = await client.post(
        f"/rfqs/{rfq_id}/lines",
        headers=headers,
        json={
            "line_no": 1,
            "canonical_item_id": item["id"],
            "quantity": "50",
            "unit": "each",
        },
    )

    assert response.status_code == 409
    assert response.json()["type"] == "rfq_line_exists"


@pytest.mark.asyncio
async def test_cross_tenant_rfq_404(
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    token = uuid4().hex[:10]
    tenant_a = Tenant.new(
        f"Rfq Cross A {token}",
        f"org-rfq-cross-a-{token}",
        slug=f"rfq-cross-a-{token}",
    )
    tenant_b = Tenant.new(
        f"Rfq Cross B {token}",
        f"org-rfq-cross-b-{token}",
        slug=f"rfq-cross-b-{token}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add_all((tenant_a, tenant_b))
        await admin.commit()

    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = app.dependency_overrides[get_session]
        app.dependency_overrides[get_session] = lambda: probe
        try:
            created = await client.post(
                "/rfqs",
                headers=auth_headers(tenant_a.id, "admin", org_id=tenant_a.auth_org_id),
                json={"title": "Cross tenant RFQ"},
            )
            response = await client.get(
                f"/rfqs/{created.json()['id']}",
                headers=auth_headers(tenant_b.id, "admin", org_id=tenant_b.auth_org_id),
            )
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


COVERS = [
    "GET /rfqs/{rfq_id}",
    "POST /items",
    "POST /rfqs",
    "POST /rfqs/{rfq_id}/lines",
]
