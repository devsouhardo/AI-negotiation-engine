"""Tenant settings API tests, including real database tenant isolation."""

import os
from collections.abc import AsyncIterator, Callable
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.jobs.supplier_score import _tenant_weights
from app.models.audit import AuditLog
from app.models.site import Site
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.rules.supplier_score import Weights
from app.services.settings import lock_region
from fastapi import FastAPI
from sqlalchemy import delete, select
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


async def _committed_tenants(engine: AsyncEngine) -> tuple[Tenant, Tenant]:
    """Create tenants on a real transaction so independent probes can see them."""

    token = uuid4().hex[:10]
    tenant_a = Tenant.new(
        f"Settings Cross A {token}",
        f"org-settings-cross-a-{token}",
        slug=f"settings-cross-a-{token}",
    )
    tenant_b = Tenant.new(
        f"Settings Cross B {token}",
        f"org-settings-cross-b-{token}",
        slug=f"settings-cross-b-{token}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add_all((tenant_a, tenant_b))
        await admin.commit()
    return tenant_a, tenant_b


async def _delete_committed_tenant(engine: AsyncEngine, tenant_id: UUID) -> None:
    """Undo the write_session commit for tenant_a: a real commit needs a real cleanup.

    Without this, the permanently committed row survives past this test and is
    visible to any later query that (like the superuser-connected local/CI test
    role) is not actually RLS-scoped, for example the plain, unfiltered
    ``select(Site)`` behind ``GET /sites``. Only tenant_a is cleaned up here:
    tenant_b's settings/site rows were written through the shared ``db`` fixture
    session, so the ``db`` fixture's own rollback undoes them; trying to delete
    tenant_b's row here too would deadlock against that still-open transaction,
    which holds a lock on it via its own insert's foreign key reference.
    """

    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
            # ALLOW_UNSCOPED only bypasses the Python-side guard; the RLS
            # policy itself still filters these DELETEs by the ambient
            # app.tenant_id GUC, which with_tenant() is what actually sets.
            # Without it, an ordinary (non-superuser) role like apron_app
            # matches zero rows here, leaving tenant_settings/site rows that
            # then block the tenant DELETE below with a foreign key error.
            async with with_tenant(admin, tenant_id):
                await admin.execute(delete(Site).where(Site.tenant_id == tenant_id))
                await admin.execute(
                    delete(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
                )
            await admin.execute(delete(Tenant).where(Tenant.id == tenant_id))
            await admin.commit()
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous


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
        json={
            "retention_days": 90,
            "checklist": {"nda_dpa_signed": "done"},
            "timezone": "Pacific/Kiritimati",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["retention_days"] == 90
    assert body["checklist"]["nda_dpa_signed"] == "done"
    assert body["timezone"] == "Pacific/Kiritimati"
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
async def test_won_definition_rejects_blank_and_overlong(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Blank, whitespace and 100,000-character won definitions all saved (#651)."""

    tenant = await _tenant(db, "put-won", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    for value in ("", "   ", "x" * 100_000):
        response = await client.put("/settings", headers=headers, json={"won_definition": value})
        assert response.status_code == 422
        assert response.json()["errors"][0]["loc"][-1] == "won_definition"

    accepted = await client.put(
        "/settings", headers=headers, json={"won_definition": "  Signed PO  "}
    )
    assert accepted.status_code == 200
    assert accepted.json()["won_definition"] == "Signed PO"


@pytest.mark.asyncio
async def test_retention_out_of_range_returns_a_field_message(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "put-retention", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await client.put(
        "/settings", headers=headers, json={"retention_days": 99_999_999_999}
    )

    assert response.status_code == 422
    error = response.json()["errors"][0]
    assert error["loc"][-1] == "retention_days"
    assert error["msg"] == "Retention must be a whole number between 30 and 36500 days."


@pytest.mark.asyncio
async def test_base_currency_must_be_iso_4217(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Three letters are not enough: ZZZ has no FX rate and turned every KPI into 0 (#646)."""

    tenant = await _tenant(db, "put-iso", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    rejected = await client.put("/settings", headers=headers, json={"base_currency": "ZZZ"})
    accepted = await client.put("/settings", headers=headers, json={"base_currency": "eur"})

    assert rejected.status_code == 422
    assert rejected.json()["type"] == "validation_error"
    assert accepted.status_code == 200
    assert accepted.json()["base_currency"] == "EUR"


@pytest.mark.asyncio
async def test_score_weights_round_trip_and_job_reads_them(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "score-weights", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    default = await client.get("/settings", headers=headers)
    assert default.json()["score_weights"] == {
        "price": 35,
        "accuracy": 20,
        "responsiveness": 15,
        "compliance": 10,
        "reliability": 15,
        "quote_discipline": 5,
    }

    new_weights = {
        "price": 50,
        "accuracy": 30,
        "responsiveness": 10,
        "compliance": 10,
        "reliability": 0,
        "quote_discipline": 0,
    }
    updated = await client.put("/settings", headers=headers, json={"score_weights": new_weights})
    assert updated.status_code == 200
    assert updated.json()["score_weights"] == new_weights
    assert (await client.get("/settings", headers=headers)).json()["score_weights"] == new_weights

    async with with_tenant(db, tenant.id):
        assert await _tenant_weights(db, tenant.id) == Weights(**new_weights)

    for bad in (
        {
            "price": 0,
            "accuracy": 0,
            "responsiveness": 0,
            "compliance": 0,
            "reliability": 0,
            "quote_discipline": 0,
        },
        {"price": -1, "accuracy": 25, "responsiveness": 20, "compliance": 15},
        {"price": 40, "accuracy": 25},
        {"price": 40, "accuracy": 25, "responsiveness": 20, "compliance": 15, "extra": 1},
    ):
        rejected = await client.put("/settings", headers=headers, json={"score_weights": bad})
        assert rejected.status_code == 422, bad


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
async def test_display_settings_readable_by_buyer(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "display-buyer", TenantIds.first)

    response = await client.get(
        "/settings/display",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    assert response.json() == {"timezone": "UTC", "base_currency": "USD"}


@pytest.mark.asyncio
async def test_display_settings_readable_by_admin_and_omits_ingest_key(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "display-admin", TenantIds.first)

    response = await client.get(
        "/settings/display",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    assert set(response.json()) == {"timezone", "base_currency"}


@pytest.mark.asyncio
async def test_unauthenticated_401(client: httpx.AsyncClient) -> None:
    response = await client.get("/settings")

    assert response.status_code == 401
    assert response.json()["type"] == "unauthenticated"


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
                    "/settings",
                    headers=auth_headers(tenant_a.id, "admin", org_id=tenant_a.auth_org_id),
                    json={"retention_days": 60},
                )
                await write_session.commit()
            finally:
                app.dependency_overrides[get_session] = original_override

        isolated = await client.get(
            "/settings", headers=auth_headers(tenant_b.id, "admin", org_id=tenant_b.auth_org_id)
        )

        assert updated.status_code == 200
        assert isolated.status_code == 200
        assert isolated.json()["retention_days"] == 365
        async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
            async with with_tenant(probe, tenant_a.id):
                own_rows = (
                    await probe.scalars(
                        select(TenantSettings).where(TenantSettings.tenant_id == tenant_a.id)
                    )
                ).all()
            async with with_tenant(probe, tenant_b.id):
                rows = (
                    await probe.scalars(
                        select(TenantSettings).where(TenantSettings.tenant_id == tenant_a.id)
                    )
                ).all()
        assert len(own_rows) == 1
        assert own_rows[0].retention_days == 60
        assert rows == []
    finally:
        await _delete_committed_tenant(engine, tenant_a.id)


@pytest.mark.asyncio
async def test_get_settings_returns_formatted_ingest_key(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    settings: Settings,
) -> None:
    tenant = await _tenant(db, "ingest-key", TenantIds.first)

    response = await client.get(
        "/settings", headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    )

    assert response.status_code == 200
    body = response.json()
    expected_address = f"in+{tenant.ingest_key}@{settings.INBOUND_EMAIL_DOMAIN}"
    assert body.get("ingest_key") == expected_address
    assert body.get("ingest_address") == expected_address


COVERS = [
    "GET /settings",
    "GET /settings/display",
    "PUT /settings",
]
