"""Negotiation policy API tests, including real database tenant isolation."""

import os
from collections.abc import AsyncIterator, Callable
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.negotiation_policy import NegotiationPolicy
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import create_probe_role, drop_probe_role, probe_url


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings, engine: AsyncEngine) -> AsyncIterator[None]:
    """Create an ordinary role so the cross-tenant assertion exercises RLS."""

    del engine  # dependency ensures Alembic has created negotiation_policy first
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for policy RLS tests")
    await create_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))
    try:
        yield
    finally:
        await drop_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))


@pytest.fixture
async def probe_engine(settings: Settings, _probe_role: None) -> AsyncIterator[AsyncEngine]:
    """Connect as NOSUPERUSER/NOBYPASSRLS for the isolation proof."""

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for policy RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID | None = None) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Policy {label}",
        slug=f"policy-{label}",
        auth_org_id=f"org-policy-{label}",
        ingest_key=f"policy-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


async def _committed_tenants(engine: AsyncEngine) -> tuple[Tenant, Tenant]:
    """Create tenants on a real transaction so independent probes can see them."""

    token = uuid4().hex[:10]
    tenant_a = Tenant.new(
        f"Policy Cross A {token}",
        f"org-policy-cross-a-{token}",
        slug=f"policy-cross-a-{token}",
    )
    tenant_b = Tenant.new(
        f"Policy Cross B {token}",
        f"org-policy-cross-b-{token}",
        slug=f"policy-cross-b-{token}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add_all((tenant_a, tenant_b))
        await admin.commit()
    return tenant_a, tenant_b


async def _delete_committed_tenant(engine: AsyncEngine, tenant_id: UUID) -> None:
    """Undo the write_session commit for tenant_a: a real commit needs a real cleanup."""

    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
            async with with_tenant(admin, tenant_id):
                await admin.execute(
                    delete(NegotiationPolicy).where(NegotiationPolicy.tenant_id == tenant_id)
                )
            await admin.execute(delete(Tenant).where(Tenant.id == tenant_id))
            await admin.commit()
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous


@pytest.mark.asyncio
async def test_get_creates_defaults_row(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "get-defaults", TenantIds.first)

    response = await client.get(
        "/policy", headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    )

    assert response.status_code == 200
    body = response.json()
    assert body["max_concession_pct"] == "12.00"
    assert body["min_supplier_score"] == 60
    assert body["spend_high_threshold"] == "25000.000000"
    assert body["payment_terms_max_days"] == 60
    assert body["allow_volume_commitments"] is False
    assert body["allow_contract_changes"] is False
    assert body["auto_send_low_risk"] is True
    assert body["medium_requires_approval"] is True


@pytest.mark.asyncio
async def test_get_is_idempotent(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "get-twice", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    first = await client.get("/policy", headers=headers)
    second = await client.get("/policy", headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]


@pytest.mark.asyncio
async def test_put_admin_updates_and_audits(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "put-audit", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await client.put(
        "/policy",
        headers=headers,
        json={"max_concession_pct": "15.00", "min_supplier_score": 70},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["max_concession_pct"] == "15.00"
    assert body["min_supplier_score"] == 70
    async with with_tenant(db, tenant.id):
        audit = await db.scalar(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant.id,
                AuditLog.action == "policy.update",
            )
        )
    assert audit is not None
    assert audit.entity_type == "negotiation_policy"
    assert audit.before is not None
    assert audit.after is not None
    assert audit.before["max_concession_pct"] == "12.00"
    assert audit.after["max_concession_pct"] == "15.00"


@pytest.mark.asyncio
async def test_put_buyer_forbidden(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "buyer-put", TenantIds.first)

    response = await client.put(
        "/policy",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"min_supplier_score": 70},
    )

    assert response.status_code == 403
    assert response.json()["type"] == "forbidden"


@pytest.mark.asyncio
async def test_put_invalid_returns_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "put-invalid", TenantIds.first)

    response = await client.put(
        "/policy",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"allow_contract_changes": True},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_cross_tenant_isolation(
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant_a, tenant_b = await _committed_tenants(engine)

    try:
        async with AsyncSession(bind=engine, expire_on_commit=False) as write_session:
            original_override = app.dependency_overrides[get_session]
            app.dependency_overrides[get_session] = lambda: write_session
            try:
                updated = await client.put(
                    "/policy",
                    headers=auth_headers(tenant_a.id, "admin", org_id=tenant_a.auth_org_id),
                    json={"min_supplier_score": 80},
                )
                await write_session.commit()
            finally:
                app.dependency_overrides[get_session] = original_override

        isolated = await client.get(
            "/policy", headers=auth_headers(tenant_b.id, "admin", org_id=tenant_b.auth_org_id)
        )

        assert updated.status_code == 200
        assert isolated.status_code == 200
        assert isolated.json()["min_supplier_score"] == 60
        async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
            async with with_tenant(probe, tenant_a.id):
                own_rows = (
                    await probe.scalars(
                        select(NegotiationPolicy).where(NegotiationPolicy.tenant_id == tenant_a.id)
                    )
                ).all()
            async with with_tenant(probe, tenant_b.id):
                rows = (
                    await probe.scalars(
                        select(NegotiationPolicy).where(NegotiationPolicy.tenant_id == tenant_a.id)
                    )
                ).all()
        assert len(own_rows) == 1
        assert own_rows[0].min_supplier_score == 80
        assert rows == []
    finally:
        await _delete_committed_tenant(engine, tenant_a.id)


COVERS = [
    "GET /policy",
    "PUT /policy",
]
