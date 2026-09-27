"""Canonical-item price history API tests."""

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.models.price_observation import PriceObservation
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import create_probe_role, drop_probe_role, probe_url


@pytest_asyncio.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings) -> AsyncIterator[None]:
    """Use a non-owner role for the cross-tenant proof."""

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for price-history RLS tests")
    await create_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))
    try:
        yield
    finally:
        await drop_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))


@pytest_asyncio.fixture
async def probe_engine(settings: Settings, _probe_role: None) -> AsyncIterator[AsyncEngine]:
    """Connect as the ordinary runtime role for tenant isolation."""

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for price-history RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID = TenantIds.first) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Price history {label}",
        slug=f"price-history-{label}",
        auth_org_id=f"org-price-history-{label}",
        ingest_key=f"price-history-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


async def _item(client: httpx.AsyncClient, headers: dict[str, str]) -> dict[str, object]:
    response = await client.post(
        "/items",
        headers=headers,
        json={"name": "Nitrile gloves", "base_unit": "each", "category": "safety"},
    )
    assert response.status_code == 201
    return cast("dict[str, object]", response.json())


async def _supplier(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    name: str = "Apex Packaging",
) -> dict[str, object]:
    response = await client.post("/suppliers", headers=headers, json={"name": name})
    assert response.status_code == 201
    return cast("dict[str, object]", response.json())


async def _observation(  # noqa: PLR0913 -- test helper mirrors the observation query contract
    client: httpx.AsyncClient,
    headers: dict[str, str],
    *,
    item_id: UUID,
    supplier_id: UUID,
    observed_at: datetime,
    quoted_price: str = "48.00",
    site_id: UUID | None = None,
    item_pack_id: UUID | None = None,
) -> dict[str, object]:
    response = await client.post(
        "/price-observations",
        headers=headers,
        json={
            "canonical_item_id": str(item_id),
            "supplier_id": str(supplier_id),
            "source_type": "invoice",
            "source_id": str(uuid4()),
            "observed_at": observed_at.isoformat(),
            "quoted_price": quoted_price,
            "quoted_unit": "each",
            "item_pack_id": None if item_pack_id is None else str(item_pack_id),
            "quantity": "1",
            "currency": "USD",
            "tax_included": False,
            "tax_rate": "0",
            "freight_amount": "0",
            "incoterm": "DAP",
            "site_id": None if site_id is None else str(site_id),
        },
    )
    assert response.status_code == 201
    return cast("dict[str, object]", response.json())


async def _normalize(  # noqa: PLR0913 -- test helper exposes each persisted normalization field
    db: AsyncSession,
    tenant_id: UUID,
    observation_id: UUID,
    *,
    status: str,
    price: Decimal | None,
    reasons: list[str] | None = None,
) -> None:
    # The same two places normalize_row writes an unresolved row's reasons to.
    async with with_tenant(db, tenant_id):
        await db.execute(
            update(PriceObservation)
            .where(PriceObservation.id == observation_id)
            .values(
                normalized_unit_price=price,
                normalization_status=status,
                unresolved_reasons=reasons or [],
                normalization_detail={"unresolved_reasons": reasons or []},
            )
        )


@pytest.mark.asyncio
async def test_observations_listed_with_normalization_fields(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "fields")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)
    pack_response = await client.post(
        f"/items/{item['id']}/packs",
        headers=headers,
        json={"pack_name": "box", "units_per_pack": 100},
    )
    assert pack_response.status_code == 201
    observation = await _observation(
        client,
        headers,
        item_id=UUID(str(item["id"])),
        supplier_id=UUID(str(supplier["id"])),
        observed_at=datetime(2026, 9, 5, tzinfo=UTC),
        quoted_price="0.48",
        item_pack_id=UUID(str(pack_response.json()["id"])),
    )
    await _normalize(
        db,
        tenant.id,
        UUID(str(observation["id"])),
        status="normalized",
        price=Decimal("0.480000"),
    )

    response = await client.get(f"/items/{item['id']}/price-history", headers=headers)

    assert response.status_code == 200
    body = response.json()
    row = body["observations"][0]
    assert row["id"] == observation["id"]
    assert row["supplier"]["name"] == supplier["name"]
    assert row["source_type"] == "invoice"
    assert row["source_ref"] == observation["source_id"]
    assert row["quoted_price"] == "0.480000"
    assert row["quoted_unit"] == "each"
    assert row["pack"]["pack_name"] == "box"
    assert row["currency"] == "USD"
    assert row["tax_included"] is False
    assert row["incoterm"] == "DAP"
    assert row["site"]["is_default"] is True
    assert row["normalized_unit_price"] == "0.480000"
    assert row["normalization_status"] == "normalized"
    assert row["confidence"] is None
    assert row["unresolved_reasons"] == []
    assert body["baseline"] is None


@pytest.mark.asyncio
async def test_monthly_series_excludes_unresolved(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "exclude-unresolved")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)
    item_id = UUID(str(item["id"]))
    supplier_id = UUID(str(supplier["id"]))
    normalized = await _observation(
        client,
        headers,
        item_id=item_id,
        supplier_id=supplier_id,
        observed_at=datetime(2026, 1, 5, tzinfo=UTC),
        quoted_price="0.47",
    )
    unresolved = await _observation(
        client,
        headers,
        item_id=item_id,
        supplier_id=supplier_id,
        observed_at=datetime(2026, 1, 12, tzinfo=UTC),
        quoted_price="99.00",
    )
    pending = await _observation(
        client,
        headers,
        item_id=item_id,
        supplier_id=supplier_id,
        observed_at=datetime(2026, 2, 1, tzinfo=UTC),
        quoted_price="100.00",
    )
    await _normalize(
        db, tenant.id, UUID(str(normalized["id"])), status="normalized", price=Decimal("0.47")
    )
    await _normalize(
        db,
        tenant.id,
        UUID(str(unresolved["id"])),
        status="unresolved",
        price=None,
        reasons=["pack_unconfirmed"],
    )

    response = await client.get(f"/items/{item['id']}/price-history", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert len(body["observations"]) == 3
    assert body["monthly"] == [
        {"month": "2026-01-01", "min": "0.470000", "median": "0.470000", "count": 1}
    ]
    unresolved_row = next(row for row in body["observations"] if row["id"] == unresolved["id"])
    assert unresolved_row["normalized_unit_price"] is None
    assert unresolved_row["unresolved_reasons"] == ["pack_unconfirmed"]
    pending_row = next(row for row in body["observations"] if row["id"] == pending["id"])
    assert pending_row["unresolved_reasons"] == []


@pytest.mark.asyncio
async def test_monthly_median_computed_in_sql(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "median")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)
    for index, value in enumerate(("0.47", "0.48", "0.52")):
        observation = await _observation(
            client,
            headers,
            item_id=UUID(str(item["id"])),
            supplier_id=UUID(str(supplier["id"])),
            observed_at=datetime(2026, 3, index + 1, tzinfo=UTC),
            quoted_price=value,
        )
        await _normalize(
            db,
            tenant.id,
            UUID(str(observation["id"])),
            status="normalized",
            price=Decimal(value),
        )

    response = await client.get(f"/items/{item['id']}/price-history", headers=headers)

    assert response.status_code == 200
    assert response.json()["monthly"][0]["median"] == "0.480000"


@pytest.mark.asyncio
async def test_site_filter_defaults_to_default_site(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "site-default")
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await _supplier(client, headers)
    assert (
        await client.put("/settings", headers=headers, json={"single_site": False})
    ).status_code == 200
    sites_response = await client.get("/sites", headers=headers)
    assert sites_response.status_code == 200
    default_id = UUID(next(site["id"] for site in sites_response.json() if site["is_default"]))
    secondary_response = await client.post(
        "/sites", headers=headers, json={"name": "Secondary", "country": "US"}
    )
    assert secondary_response.status_code == 201
    secondary_id = UUID(secondary_response.json()["id"])
    item_id = UUID(str(item["id"]))
    supplier_id = UUID(str(supplier["id"]))
    default_observation = await _observation(
        client,
        headers,
        item_id=item_id,
        supplier_id=supplier_id,
        observed_at=datetime(2026, 4, 1, tzinfo=UTC),
        quoted_price="0.47",
        site_id=default_id,
    )
    await _observation(
        client,
        headers,
        item_id=item_id,
        supplier_id=supplier_id,
        observed_at=datetime(2026, 4, 2, tzinfo=UTC),
        quoted_price="0.99",
        site_id=secondary_id,
    )

    response = await client.get(f"/items/{item['id']}/price-history", headers=headers)

    assert response.status_code == 200
    assert [row["id"] for row in response.json()["observations"]] == [default_observation["id"]]

    compare_response = await client.put(
        "/settings", headers=headers, json={"compare_across_sites": True}
    )
    assert compare_response.status_code == 200
    across_sites = await client.get(f"/items/{item['id']}/price-history", headers=headers)
    assert across_sites.status_code == 200
    assert len(across_sites.json()["observations"]) == 2


@pytest.mark.asyncio
async def test_supplier_filter(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "supplier-filter")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    first_supplier = await _supplier(client, headers, "Apex Packaging")
    second_supplier = await _supplier(client, headers, "Meridian Supplies")
    first_observation = await _observation(
        client,
        headers,
        item_id=UUID(str(item["id"])),
        supplier_id=UUID(str(first_supplier["id"])),
        observed_at=datetime(2026, 5, 1, tzinfo=UTC),
    )
    second_observation = await _observation(
        client,
        headers,
        item_id=UUID(str(item["id"])),
        supplier_id=UUID(str(second_supplier["id"])),
        observed_at=datetime(2026, 5, 2, tzinfo=UTC),
    )

    response = await client.get(
        f"/items/{item['id']}/price-history?supplier_id={first_supplier['id']}",
        headers=headers,
    )

    assert response.status_code == 200
    assert [row["id"] for row in response.json()["observations"]] == [first_observation["id"]]
    assert second_observation["id"] not in [row["id"] for row in response.json()["observations"]]


@pytest.mark.asyncio
async def test_cross_tenant_404(
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    token = uuid4().hex[:10]
    tenant_a = Tenant.new(
        f"Price history cross A {token}",
        f"org-price-history-cross-a-{token}",
        slug=f"price-history-cross-a-{token}",
    )
    tenant_b = Tenant.new(
        f"Price history cross B {token}",
        f"org-price-history-cross-b-{token}",
        slug=f"price-history-cross-b-{token}",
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
            response = await client.get(f"/items/{item['id']}/price-history", headers=headers_b)
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


COVERS = [
    "GET /items/{item_id}/price-history",
    "GET /sites",
    "POST /items",
    "POST /items/{item_id}/packs",
    "POST /price-observations",
    "POST /sites",
    "POST /suppliers",
    "PUT /settings",
]
