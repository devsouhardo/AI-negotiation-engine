"""Price-observation append-only fact API tests."""

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.models.price_observation import PriceObservation
from app.models.site import Site
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import ROLE, admin_connection, create_probe_role, drop_probe_role, probe_url


@pytest_asyncio.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings, engine: AsyncEngine) -> AsyncIterator[None]:
    """Use an ordinary role for the cross-tenant and privilege proofs."""

    del engine
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for price-observation RLS tests")
    await create_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))
    try:
        yield
    finally:
        await drop_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))


@pytest_asyncio.fixture
async def probe_engine(settings: Settings, _probe_role: None) -> AsyncIterator[AsyncEngine]:
    """Connect as NOSUPERUSER/NOBYPASSRLS for isolation and privilege checks."""

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for price-observation RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Price observations {label}",
        slug=f"price-observations-{label}",
        auth_org_id=f"org-price-observations-{label}",
        ingest_key=f"price-observations-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


async def _item(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    *,
    name: str = "Nitrile gloves",
) -> httpx.Response:
    return await client.post(
        "/items",
        headers=headers,
        json={"name": name, "base_unit": "each", "category": "safety"},
    )


async def _supplier(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    *,
    name: str = "Apex Packaging",
) -> httpx.Response:
    return await client.post("/suppliers", headers=headers, json={"name": name})


def _payload(
    item_id: str,
    supplier_id: str,
    *,
    observed_at: datetime | None = None,
    source_type: str = "invoice",
    source_id: str | None = None,
) -> dict[str, object]:
    return {
        "canonical_item_id": item_id,
        "supplier_id": supplier_id,
        "source_type": source_type,
        "source_id": source_id or str(uuid4()),
        "observed_at": (observed_at or datetime.now(UTC)).isoformat(),
        "quoted_price": "48.00",
        "quoted_unit": "box",
        "item_pack_id": None,
        "quantity": "1",
        "currency": "USD",
        "tax_included": True,
        "tax_rate": "0.2000",
        "freight_amount": "5.00",
        "incoterm": "DAP",
        "payment_terms": "net 30",
        "site_id": None,
    }


async def _create_observation(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    *,
    item_id: str,
    supplier_id: str,
    **overrides: object,
) -> httpx.Response:
    payload = _payload(item_id, supplier_id)
    payload.update(overrides)
    return await client.post("/price-observations", headers=headers, json=payload)


@pytest.mark.asyncio
async def test_create_observation_pending_status(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)

    response = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
    )

    assert response.status_code == 201
    body = response.json()
    assert body["normalization_status"] == "pending"
    assert body["normalized_unit_price"] is None
    async with with_tenant(db, tenant.id):
        default_site_id = await db.scalar(
            select(Site.id).where(Site.tenant_id == tenant.id, Site.is_default.is_(True))
        )
    assert default_site_id is not None
    assert body["site_id"] == str(default_site_id)


@pytest.mark.asyncio
async def test_duplicate_source_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "duplicate", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)
    source_id = str(uuid4())

    first = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
        source_id=source_id,
    )
    second = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
        source_id=source_id,
    )

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["type"] == "observation_exists"


@pytest.mark.asyncio
async def test_tax_rate_as_percent_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "tax-percent", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)

    response = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
        tax_rate=20,
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_bad_incoterm_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "incoterm", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)

    response = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
        incoterm="INVALID",
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_unknown_item_reference_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "unknown-item", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)

    response = await _create_observation(
        client,
        headers,
        item_id=str(uuid4()),
        supplier_id=supplier.json()["id"],
    )

    assert response.status_code == 422
    assert response.json()["type"] == "unknown_reference"


@pytest.mark.asyncio
async def test_list_filters_and_order(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "list", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)
    other_supplier = await _supplier(client, headers, name="Meridian Foods")
    base = datetime(2026, 9, 10, tzinfo=UTC)

    oldest = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
        observed_at=(base + timedelta(days=1)).isoformat(),
        source_id=str(uuid4()),
    )
    newest = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
        observed_at=(base + timedelta(days=3)).isoformat(),
        source_id=str(uuid4()),
    )
    excluded = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=other_supplier.json()["id"],
        observed_at=(base + timedelta(days=4)).isoformat(),
        source_id=str(uuid4()),
    )
    assert oldest.status_code == newest.status_code == excluded.status_code == 201

    response = await client.get(
        "/price-observations",
        headers=headers,
        params={
            "supplier_id": supplier.json()["id"],
            "since": (base + timedelta(days=2)).isoformat(),
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert [row["id"] for row in body["items"]] == [newest.json()["id"]]


@pytest.mark.asyncio
async def test_list_includes_unmapped_observation(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """An imported row lands before item matching, with no canonical item (#673)."""

    tenant = await _tenant(db, "unmapped", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)
    async with with_tenant(db, tenant.id):
        db.add(
            PriceObservation.new(
                tenant_id=tenant.id,
                canonical_item_id=None,
                supplier_id=UUID(supplier.json()["id"]),
                source_type="csv",
                source_id=uuid4(),
                observed_at=datetime(2026, 9, 10, tzinfo=UTC),
                quoted_price=Decimal("48.00"),
                quoted_unit="box",
                currency="USD",
            )
        )
        await db.flush()

    response = await client.get("/price-observations", headers=headers)

    assert response.status_code == 200
    assert [row["canonical_item_id"] for row in response.json()["items"]] == [None]


@pytest.mark.asyncio
async def test_update_route_405(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "update-route", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)
    observation = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
    )

    put = await client.put(
        f"/price-observations/{observation.json()['id']}", headers=headers, json={}
    )
    patch = await client.patch(
        f"/price-observations/{observation.json()['id']}", headers=headers, json={}
    )

    assert put.status_code == 405
    assert patch.status_code == 405


@pytest.mark.asyncio
async def test_delete_route_405(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "delete-route", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)
    observation = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
    )

    response = await client.delete(
        f"/price-observations/{observation.json()['id']}", headers=headers
    )

    assert response.status_code == 405


@pytest.mark.asyncio
async def test_trigger_blocks_fact_update(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "trigger-block", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)
    observation = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
    )
    observation_id = UUID(observation.json()["id"])

    with pytest.raises(DBAPIError, match="append-only"):
        async with with_tenant(db, tenant.id):
            await db.execute(
                text("UPDATE price_observation SET quoted_price = 49 WHERE id = :id"),
                {"id": observation_id},
            )
    await db.rollback()


@pytest.mark.asyncio
async def test_trigger_allows_normalization_update(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "trigger-normalization", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)
    observation = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
    )
    observation_id = UUID(observation.json()["id"])

    async with with_tenant(db, tenant.id):
        await db.execute(
            text(
                "UPDATE price_observation "
                "SET normalized_unit_price = :price, normalization_status = 'normalized', "
                "normalization_detail = :detail "
                "WHERE id = :id"
            ),
            {"price": "0.480000", "detail": '{"confidence": "high"}', "id": observation_id},
        )
        row = (
            await db.execute(
                text("SELECT normalized_unit_price FROM price_observation WHERE id = :id"),
                {"id": observation_id},
            )
        ).scalar_one()
    await db.rollback()

    assert row == Decimal("0.480000")


@pytest.mark.asyncio
async def test_delete_revoked(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    settings: Settings,
    probe_engine: AsyncEngine,
) -> None:
    tenant = await _tenant(db, "delete-revoked", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)
    observation = await _create_observation(
        client,
        headers,
        item_id=item.json()["id"],
        supplier_id=supplier.json()["id"],
    )
    observation_id = UUID(observation.json()["id"])

    database_url = settings.DATABASE_URL_TEST
    assert database_url is not None
    # REVOKE requires being the grantor or the table owner: rls_probe's DELETE
    # grant was made by the admin/migrate role in the _probe_role fixture, so
    # revoking it must go through that same role, not database_url itself
    # once that points at a real non-owner role like apron_app.
    admin_url = str(settings.DATABASE_URL_TEST_MIGRATE or database_url)
    admin = await admin_connection(admin_url)
    try:
        await admin.execute(f"REVOKE DELETE ON price_observation FROM {ROLE}")
    finally:
        await admin.close()
    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        with pytest.raises(DBAPIError, match="permission denied"):
            async with with_tenant(probe, tenant.id):
                await probe.execute(
                    text("DELETE FROM price_observation WHERE id = :id"),
                    {"id": observation_id},
                )
    await db.rollback()


@pytest.mark.asyncio
async def test_cross_tenant_404(
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    token = uuid4().hex[:10]
    tenant_a = Tenant(
        id=uuid4(),
        name=f"Price observations Cross A {token}",
        slug=f"price-observations-cross-a-{token}",
        auth_org_id=f"org-price-observations-cross-a-{token}",
        ingest_key=f"price-observations-cross-a-key-{token}",
    )
    tenant_b = Tenant(
        id=uuid4(),
        name=f"Price observations Cross B {token}",
        slug=f"price-observations-cross-b-{token}",
        auth_org_id=f"org-price-observations-cross-b-{token}",
        ingest_key=f"price-observations-cross-b-key-{token}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add_all((tenant_a, tenant_b))
        await admin.commit()

    headers_a = auth_headers(tenant_a.id, "admin", org_id=tenant_a.auth_org_id)
    headers_b = auth_headers(tenant_b.id, "admin", org_id=tenant_b.auth_org_id)
    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = app.dependency_overrides[get_session]
        app.dependency_overrides[get_session] = lambda: probe
        try:
            item = await _item(client, headers_a, name="Cross tenant gloves")
            supplier = await _supplier(client, headers_a, name="Cross tenant supplier")
            observation = await _create_observation(
                client,
                headers_a,
                item_id=item.json()["id"],
                supplier_id=supplier.json()["id"],
            )
            response = await client.get(
                f"/price-observations/{observation.json()['id']}", headers=headers_b
            )
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


COVERS = [
    "GET /price-observations",
    "GET /price-observations/{observation_id}",
    "POST /items",
    "POST /price-observations",
    "POST /suppliers",
]
