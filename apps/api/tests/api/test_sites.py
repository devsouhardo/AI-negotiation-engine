"""Site API, defaults, migration backfill, and tenant isolation tests."""

from collections.abc import AsyncIterator, Callable
from datetime import date
from decimal import Decimal
from uuid import UUID

import httpx
import pytest
from app.config import Settings
from app.db.tenant import with_tenant
from app.models.purchase import PurchaseOrder, PurchaseOrderLine
from app.models.site import Site
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import create_probe_role, drop_probe_role, probe_url


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings, engine: AsyncEngine) -> AsyncIterator[None]:
    """Use a non-owner role for the site isolation proof."""

    del engine
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for site RLS tests")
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
        pytest.skip("DATABASE_URL_TEST is required for site RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Site {label}",
        slug=f"site-{label}",
        auth_org_id=f"org-site-{label}",
        ingest_key=f"site-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


@pytest.mark.asyncio
async def test_default_site_created_once_per_tenant(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "default", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    first = await client.get("/sites", headers=headers)
    second = await client.get("/sites", headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(first.json()) == 1
    assert first.json()[0]["id"] == second.json()[0]["id"]
    assert first.json()[0]["is_default"] is True


@pytest.mark.asyncio
async def test_create_site_409_when_single_site(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "single", TenantIds.first)

    response = await client.post(
        "/sites",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"name": "Warehouse", "country": "US"},
    )

    assert response.status_code == 409
    assert response.json()["type"] == "single_site_enabled"


@pytest.mark.asyncio
async def test_only_one_default_per_tenant(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "unique-default", TenantIds.first)
    tenant_id = tenant.id
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    enabled = await client.put("/settings", headers=headers, json={"single_site": False})
    assert enabled.status_code == 200

    first = await client.post(
        "/sites",
        headers=headers,
        json={"name": "East", "country": "US", "is_default": True},
    )
    second = await client.post(
        "/sites",
        headers=headers,
        json={"name": "West", "country": "US", "is_default": True},
    )

    assert first.status_code == 409
    assert second.status_code == 409
    async with with_tenant(db, tenant_id):
        assert (
            await db.scalar(
                select(Site.id).where(Site.tenant_id == tenant_id, Site.is_default.is_(True))
            )
            is not None
        )


@pytest.mark.asyncio
async def test_backfill_assigns_default_site_to_existing_lines(
    db: AsyncSession,
) -> None:
    tenant = await _tenant(db, "backfill", TenantIds.first)
    tenant_id = tenant.id
    await db.commit()
    async with with_tenant(db, tenant.id):
        site = Site.new(tenant_id=tenant_id, name="Default", country="US", is_default=True)
        db.add(site)
        await db.flush()
        settings = TenantSettings.new(tenant_id)
        db.add(settings)
        supplier = Supplier.new(
            tenant_id=tenant_id,
            name="Backfill Supplier",
            normalized_name="backfill supplier",
        )
        db.add(supplier)
        await db.flush()
        order = PurchaseOrder.new(
            tenant_id=tenant_id,
            supplier_id=supplier.id,
            po_number="BACKFILL-1",
            ordered_at=date(2026, 9, 13),
            currency="USD",
            source_hash="a" * 64,
        )
        db.add(order)
        await db.flush()
        line = PurchaseOrderLine.new(
            tenant_id=tenant_id,
            purchase_order_id=order.id,
            line_no=1,
            catalog_item_id=None,
            description="Backfill line",
            quantity=Decimal("1"),
            unit="each",
            unit_price=Decimal("1"),
        )
        db.add(line)
        await db.flush()

    async with with_tenant(db, tenant_id):
        await db.execute(
            text(
                """
                UPDATE purchase_order_line AS line
                SET site_id = site.id
                FROM site
                JOIN tenant_settings AS settings ON settings.tenant_id = site.tenant_id
                WHERE line.tenant_id = settings.tenant_id
                  AND site.is_default IS TRUE
                  AND settings.single_site IS TRUE
                  AND line.site_id IS NULL
                """
            )
        )
        row = await db.scalar(
            select(PurchaseOrderLine).where(PurchaseOrderLine.tenant_id == tenant_id)
        )
        assert row is not None
        await db.refresh(row)
    assert row is not None
    assert row.site_id == site.id


@pytest.mark.asyncio
async def test_rls_on_site(
    db: AsyncSession,
    probe_engine: AsyncEngine,
) -> None:
    tenant_a = await _tenant(db, "rls-a", TenantIds.first)
    tenant_b = await _tenant(db, "rls-b", TenantIds.second)
    await db.commit()
    async with with_tenant(db, tenant_a.id):
        db.add(Site.new(tenant_id=tenant_a.id, name="A", country="US", is_default=True))
        await db.flush()

    async with (
        AsyncSession(bind=probe_engine, expire_on_commit=False) as probe,
        with_tenant(probe, tenant_b.id),
    ):
        rows = (await probe.scalars(select(Site).where(Site.tenant_id == tenant_a.id))).all()
    assert rows == []


@pytest.mark.asyncio
async def test_buyer_cannot_create_site_403(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "buyer", TenantIds.first)
    admin_headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    enabled = await client.put("/settings", headers=admin_headers, json={"single_site": False})
    assert enabled.status_code == 200

    response = await client.post(
        "/sites",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"name": "Buyer site", "country": "US"},
    )

    assert response.status_code == 403
    assert response.json()["type"] == "forbidden"


COVERS = [
    "GET /sites",
    "POST /sites",
    "PUT /settings",
]
