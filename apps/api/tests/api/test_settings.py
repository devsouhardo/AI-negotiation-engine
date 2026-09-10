"""Tenant settings API tests, including real database tenant isolation."""

from collections.abc import AsyncIterator, Callable
from uuid import UUID

import httpx
import pytest
from app.config import Settings
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.services.settings import lock_region
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import create_probe_role, drop_probe_role, probe_url


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings, engine: AsyncEngine) -> AsyncIterator[None]:
    """Create an ordinary role so the cross-tenant assertion exercises RLS."""

    del engine  # dependency ensures Alembic has created tenant_settings first
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for settings RLS tests")
    await create_probe_role(str(database_url))
    try:
        yield
    finally:
        await drop_probe_role(str(database_url))


@pytest.fixture
async def probe_engine(settings: Settings, _probe_role: None) -> AsyncIterator[AsyncEngine]:
    """Connect as NOSUPERUSER/NOBYPASSRLS for the isolation proof."""

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for settings RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID | None = None) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Settings {label}",
        slug=f"settings-{label}",
        auth_org_id=f"org-settings-{label}",
        ingest_key=f"settings-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


@pytest.mark.asyncio
async def test_get_creates_defaults(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "get-defaults", TenantIds.first)

    response = await client.get(
        "/settings", headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    )

    assert response.status_code == 200
    body = response.json()
    assert body["region"] == "us"
    assert body["retention_days"] == 365
    assert body["digest_enabled"] is True
    assert body["autonomy_level"] == 1
    assert body["tax_default"] == "unknown"
    assert body["region_locked"] is False


@pytest.mark.asyncio
async def test_get_twice_returns_same_row(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "get-twice", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    first = await client.get("/settings", headers=headers)
    second = await client.get("/settings", headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]


@pytest.mark.asyncio
async def test_put_updates_and_audits(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "put-audit", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await client.put(
        "/settings",
        headers=headers,
        json={"retention_days": 90, "checklist": {"nda_dpa_signed": "done"}},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["retention_days"] == 90
    assert body["checklist"]["nda_dpa_signed"] == "done"
    async with with_tenant(db, tenant.id):
        audit = await db.scalar(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant.id,
                AuditLog.action == "tenant_settings.update",
            )
        )
    assert audit is not None


@pytest.mark.asyncio
async def test_put_region_before_lock_ok(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "region-before-lock", TenantIds.first)

    response = await client.put(
        "/settings",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"region": "eu"},
    )

    assert response.status_code == 200
    assert response.json()["region"] == "eu"


@pytest.mark.asyncio
async def test_put_region_after_lock_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "region-after-lock", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    initial = await client.get("/settings", headers=headers)
    assert initial.status_code == 200

    async with with_tenant(db, tenant.id):
        await lock_region(db, tenant.id)

    changed = await client.put("/settings", headers=headers, json={"region": "eu"})
    same = await client.put("/settings", headers=headers, json={"region": "us"})

    assert changed.status_code == 409
    assert changed.json()["type"] == "region_locked"
    assert same.status_code == 200


@pytest.mark.asyncio
async def test_put_invalid_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "put-invalid", TenantIds.first)

    response = await client.put(
        "/settings",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"retention_days": 10},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_buyer_get_403(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "buyer-get", TenantIds.first)

    response = await client.get(
        "/settings", headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    )

    assert response.status_code == 403
    assert response.json()["type"] == "forbidden"


@pytest.mark.asyncio
async def test_buyer_put_403(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "buyer-put", TenantIds.first)

    response = await client.put(
        "/settings",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"retention_days": 90},
    )

    assert response.status_code == 403
    assert response.json()["type"] == "forbidden"


@pytest.mark.asyncio
async def test_unauthenticated_401(client: httpx.AsyncClient) -> None:
    response = await client.get("/settings")

    assert response.status_code == 401
    assert response.json()["type"] == "unauthenticated"


@pytest.mark.asyncio
async def test_cross_tenant_isolation(
    client: httpx.AsyncClient,
    db: AsyncSession,
    probe_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant_a = await _tenant(db, "cross-a", TenantIds.first)
    tenant_b = await _tenant(db, "cross-b", TenantIds.second)

    updated = await client.put(
        "/settings",
        headers=auth_headers(tenant_a.id, "admin", org_id=tenant_a.auth_org_id),
        json={"retention_days": 60},
    )
    isolated = await client.get(
        "/settings", headers=auth_headers(tenant_b.id, "admin", org_id=tenant_b.auth_org_id)
    )

    assert updated.status_code == 200
    assert isolated.status_code == 200
    assert isolated.json()["retention_days"] == 365
    async with (
        AsyncSession(bind=probe_engine, expire_on_commit=False) as probe,
        with_tenant(probe, tenant_b.id),
    ):
        rows = (
            await probe.scalars(
                select(TenantSettings).where(TenantSettings.tenant_id == tenant_a.id)
            )
        ).all()
    assert rows == []
