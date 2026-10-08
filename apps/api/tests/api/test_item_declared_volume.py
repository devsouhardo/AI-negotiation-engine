"""API tests for updating and reading a canonical item's declared annual volume."""

from collections.abc import AsyncIterator, Callable
from uuid import UUID, uuid4

import httpx
import pytest
from app.ai.errors import ModelUnavailable
from app.config import Settings
from app.db.session import get_session
from app.models.tenant import Tenant
from app.services import item_matching
from fastapi import FastAPI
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
        pytest.skip("DATABASE_URL_TEST is required for item RLS tests")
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
        pytest.skip("DATABASE_URL_TEST is required for item RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Declared volume {label}",
        slug=f"declared-volume-{label}",
        auth_org_id=f"org-declared-volume-{label}",
        ingest_key=f"declared-volume-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


async def _item(client: httpx.AsyncClient, headers: dict[str, str]) -> httpx.Response:
    return await client.post(
        "/items",
        headers=headers,
        json={"name": "Corrugated boxes", "base_unit": "each", "category": "packaging"},
    )


@pytest.mark.asyncio
async def test_put_item_declared_volume_and_read_back(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "put", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)

    put_response = await client.put(
        f"/items/{item.json()['id']}",
        headers=headers,
        json={"declared_annual_volume": "48000"},
    )
    assert put_response.status_code == 200
    assert put_response.json()["declared_annual_volume"] == "48000.000000"

    get_response = await client.get(f"/items/{item.json()['id']}", headers=headers)
    assert get_response.status_code == 200
    assert get_response.json()["declared_annual_volume"] == "48000.000000"


@pytest.mark.asyncio
async def test_rename_survives_a_failed_embedding_refresh(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A model outage must not turn a rename into a 500 (found by the contract fuzz, #675)."""

    async def unavailable(*args: object, **kwargs: object) -> None:
        raise ModelUnavailable("embedding unavailable")

    monkeypatch.setattr(item_matching, "refresh_embedding", unavailable)
    tenant = await _tenant(db, "rename", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)

    response = await client.put(
        f"/items/{item.json()['id']}", headers=headers, json={"name": "Shipping boxes"}
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Shipping boxes"


@pytest.mark.asyncio
async def test_put_negative_declared_volume_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "negative", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)

    response = await client.put(
        f"/items/{item.json()['id']}",
        headers=headers,
        json={"declared_annual_volume": "-1"},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_other_tenant_item_404(  # noqa: PLR0913, PLR0917 -- isolation fixture wiring
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    del db
    token = uuid4().hex[:10]
    tenant_a = Tenant.new(
        f"Declared volume cross A {token}",
        f"org-declared-volume-cross-a-{token}",
        slug=f"declared-volume-cross-a-{token}",
    )
    tenant_b = Tenant.new(
        f"Declared volume cross B {token}",
        f"org-declared-volume-cross-b-{token}",
        slug=f"declared-volume-cross-b-{token}",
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
            item = await _item(client, headers_a)
            response = await client.put(
                f"/items/{item.json()['id']}",
                headers=headers_b,
                json={"declared_annual_volume": "1000"},
            )
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


COVERS = [
    "GET /items/{item_id}",
    "POST /items",
    "PUT /items/{item_id}",
]
