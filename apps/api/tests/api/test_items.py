"""Canonical item, item-pack, and catalog-item API tests."""

from collections.abc import AsyncIterator, Callable
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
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
        name=f"Items {label}",
        slug=f"items-{label}",
        auth_org_id=f"org-items-{label}",
        ingest_key=f"items-key-{label}",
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


@pytest.mark.asyncio
async def test_create_item_and_duplicate_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    first = await _item(client, headers)
    second = await _item(client, headers)

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["type"] == "canonical_item_exists"


@pytest.mark.asyncio
async def test_create_pack_without_units_is_unconfirmed(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "pack-no-units", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)

    response = await client.post(
        f"/items/{item.json()['id']}/packs", headers=headers, json={"pack_name": "box"}
    )

    assert response.status_code == 201
    assert response.json()["units_per_pack"] is None
    assert response.json()["confirmed"] is False


@pytest.mark.asyncio
async def test_create_pack_with_units_still_unconfirmed(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "pack-with-units", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)

    response = await client.post(
        f"/items/{item.json()['id']}/packs",
        headers=headers,
        json={"pack_name": "box", "units_per_pack": "100"},
    )

    assert response.status_code == 201
    assert response.json()["units_per_pack"] == "100.000000"
    assert response.json()["confirmed"] is False
    assert response.json()["confirmed_by"] is None


@pytest.mark.asyncio
async def test_pack_units_zero_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "pack-zero", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)

    response = await client.post(
        f"/items/{item.json()['id']}/packs",
        headers=headers,
        json={"pack_name": "box", "units_per_pack": 0},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_confirm_unresolved_pack_without_units_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "confirm-unresolved", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    pack = await client.post(
        f"/items/{item.json()['id']}/packs", headers=headers, json={"pack_name": "stack"}
    )

    response = await client.post(f"/packs/{pack.json()['id']}/confirm", headers=headers)

    assert response.status_code == 409
    assert response.json()["type"] == "pack_unresolved"


@pytest.mark.asyncio
async def test_confirm_pack_sets_by_and_at_and_audits(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "confirm", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    pack = await client.post(
        f"/items/{item.json()['id']}/packs", headers=headers, json={"pack_name": "box"}
    )

    response = await client.post(
        f"/packs/{pack.json()['id']}/confirm",
        headers=headers,
        json={"units_per_pack": "100"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["confirmed"] is True
    assert body["confirmed_by"] is not None
    assert body["confirmed_at"] is not None
    async with with_tenant(db, tenant.id):
        audit = await db.scalar(
            select(AuditLog).where(
                AuditLog.action == "pack.confirm", AuditLog.entity_id == UUID(pack.json()["id"])
            )
        )
    assert audit is not None
    assert audit.actor_id == UUID(body["confirmed_by"])


@pytest.mark.asyncio
async def test_confirm_is_idempotent(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "confirm-idempotent", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    pack = await client.post(
        f"/items/{item.json()['id']}/packs",
        headers=headers,
        json={"pack_name": "box", "units_per_pack": "100"},
    )
    first = await client.post(f"/packs/{pack.json()['id']}/confirm", headers=headers)
    second = await client.post(f"/packs/{pack.json()['id']}/confirm", headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["confirmed_at"] == second.json()["confirmed_at"]


@pytest.mark.asyncio
async def test_confirm_changing_units_after_confirm_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "confirm-change", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    pack = await client.post(
        f"/items/{item.json()['id']}/packs", headers=headers, json={"pack_name": "box"}
    )
    first = await client.post(
        f"/packs/{pack.json()['id']}/confirm",
        headers=headers,
        json={"units_per_pack": "100"},
    )
    second = await client.post(
        f"/packs/{pack.json()['id']}/confirm",
        headers=headers,
        json={"units_per_pack": "200"},
    )

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["type"] == "pack_already_confirmed"


async def _confirm_units(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    units: str,
) -> httpx.Response:
    tenant = await _tenant(db, "confirm-bounds", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    pack = await client.post(
        f"/items/{item.json()['id']}/packs", headers=headers, json={"pack_name": "box"}
    )
    return await client.post(
        f"/packs/{pack.json()['id']}/confirm", headers=headers, json={"units_per_pack": units}
    )


@pytest.mark.asyncio
async def test_confirm_with_too_many_digits_is_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    # units_per_pack is Numeric(18, 6): 13 whole digits overflow the column.
    response = await _confirm_units(client, db, auth_headers, "10000000000000")

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_confirm_below_scale_is_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    # Seven places would round to 0 on insert and break the positive-units rule.
    response = await _confirm_units(client, db, auth_headers, "0.0000001")

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_db_check_rejects_confirmed_without_units(
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    client: httpx.AsyncClient,
) -> None:
    tenant = await _tenant(db, "db-check", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    pack = await client.post(
        f"/items/{item.json()['id']}/packs", headers=headers, json={"pack_name": "box"}
    )
    pack_id = UUID(pack.json()["id"])

    with pytest.raises(IntegrityError):
        async with with_tenant(db, tenant.id):
            await db.execute(
                text(
                    "UPDATE item_pack SET confirmed = true, units_per_pack = NULL "
                    "WHERE id = :pack_id"
                ),
                {"pack_id": pack_id},
            )
            await db.flush()


@pytest.mark.asyncio
async def test_catalog_item_pack_must_match_item_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "catalog-mismatch", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    first_item = await _item(client, headers, name="Gloves")
    second_item = await _item(client, headers, name="Masks")
    supplier = await client.post("/suppliers", headers=headers, json={"name": "Apex Catalog"})
    pack = await client.post(
        f"/items/{first_item.json()['id']}/packs", headers=headers, json={"pack_name": "box"}
    )

    response = await client.post(
        "/catalog-items",
        headers=headers,
        json={
            "supplier_id": supplier.json()["id"],
            "description": "Masks",
            "canonical_item_id": second_item.json()["id"],
            "item_pack_id": pack.json()["id"],
        },
    )

    assert response.status_code == 422
    assert response.json()["type"] == "pack_item_mismatch"


@pytest.mark.asyncio
async def test_catalog_item_sku_unique_per_supplier_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "catalog-sku", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    first_supplier = await client.post("/suppliers", headers=headers, json={"name": "Apex SKU"})
    second_supplier = await client.post(
        "/suppliers", headers=headers, json={"name": "Meridian SKU"}
    )
    payload = {
        "supplier_sku": "SKU-100",
        "description": "Nitrile gloves",
        "canonical_item_id": item.json()["id"],
    }
    first = await client.post(
        "/catalog-items",
        headers=headers,
        json={"supplier_id": first_supplier.json()["id"], **payload},
    )
    other_supplier = await client.post(
        "/catalog-items",
        headers=headers,
        json={"supplier_id": second_supplier.json()["id"], **payload},
    )
    duplicate = await client.post(
        "/catalog-items",
        headers=headers,
        json={"supplier_id": first_supplier.json()["id"], **payload},
    )

    assert first.status_code == 201
    assert other_supplier.status_code == 201
    assert duplicate.status_code == 409


@pytest.mark.asyncio
async def test_unmapped_catalog_item_is_mapped_by_creating_an_item(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """#672: the /items mapping form lists, then maps, an unmapped catalog row."""

    tenant = await _tenant(db, "map-create", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await client.post("/suppliers", headers=headers, json={"name": "Apex Map"})
    catalog = await client.post(
        "/catalog-items",
        headers=headers,
        json={"supplier_id": supplier.json()["id"], "description": "Olive oil 6 x 1l"},
    )

    unmapped = await client.get("/catalog-items/unmapped", headers=headers)
    assert unmapped.status_code == 200
    rows = unmapped.json()
    assert [row["id"] for row in rows] == [catalog.json()["id"]]
    assert rows[0]["supplier_name"] == "Apex Map"
    assert rows[0]["candidates"] == []

    mapped = await client.post(
        f"/catalog-items/{catalog.json()['id']}/map",
        headers=headers,
        json={
            "create_item": {
                "name": "Olive oil",
                "base_unit": "l",
                "pack_name": "case",
                "units_per_pack": "6",
            }
        },
    )
    assert mapped.status_code == 200
    body = mapped.json()
    assert body["canonical_item_id"] is not None
    assert body["match_method"] == "human"
    packs = await client.get(f"/items/{body['canonical_item_id']}", headers=headers)
    assert [(p["pack_name"], p["confirmed"]) for p in packs.json()["packs"]] == [("case", True)]
    after = await client.get("/catalog-items/unmapped", headers=headers)
    assert after.json() == []


@pytest.mark.asyncio
async def test_map_catalog_item_picks_an_existing_item(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "map-pick", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    item = await _item(client, headers)
    supplier = await client.post("/suppliers", headers=headers, json={"name": "Apex Pick"})
    catalog = await client.post(
        "/catalog-items",
        headers=headers,
        json={"supplier_id": supplier.json()["id"], "description": "Gloves nitrile M"},
    )

    both = await client.post(
        f"/catalog-items/{catalog.json()['id']}/map",
        headers=headers,
        json={
            "canonical_item_id": item.json()["id"],
            "create_item": {"name": "x", "base_unit": "each"},
        },
    )
    mapped = await client.post(
        f"/catalog-items/{catalog.json()['id']}/map",
        headers=headers,
        json={"canonical_item_id": item.json()["id"]},
    )

    assert both.status_code == 422
    assert mapped.status_code == 200
    assert mapped.json()["canonical_item_id"] == item.json()["id"]


@pytest.mark.asyncio
async def test_cross_tenant_pack_confirm_404(  # noqa: PLR0913, PLR0917 -- isolation fixture wiring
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
        f"Items Cross A {token}",
        f"org-items-cross-a-{token}",
        slug=f"items-cross-a-{token}",
    )
    tenant_b = Tenant.new(
        f"Items Cross B {token}",
        f"org-items-cross-b-{token}",
        slug=f"items-cross-b-{token}",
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
            item = await _item(client, headers_a, name="Cross tenant gloves")
            pack = await client.post(
                f"/items/{item.json()['id']}/packs", headers=headers_a, json={"pack_name": "box"}
            )
            response = await client.post(
                f"/packs/{pack.json()['id']}/confirm",
                headers=headers_b,
                json={"units_per_pack": "100"},
            )
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


COVERS = [
    "GET /catalog-items/unmapped",
    "POST /catalog-items",
    "POST /catalog-items/{catalog_item_id}/map",
    "POST /items",
    "POST /items/{item_id}/packs",
    "POST /packs/{pack_id}/confirm",
    "POST /suppliers",
]


async def _item_names(client: httpx.AsyncClient, headers: dict[str, str], q: str) -> list[str]:
    response = await client.get("/items", headers=headers, params={"q": q})
    assert response.status_code == 200
    return sorted(item["name"] for item in response.json()["items"])


@pytest.mark.asyncio
async def test_search_percent_is_literal(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "search-literal", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    await _item(client, headers, name="Nitrile gloves")
    await _item(client, headers, name="Tape 50% recycled")

    assert await _item_names(client, headers, "%") == ["Tape 50% recycled"]
    assert await _item_names(client, headers, "_") == []


@pytest.mark.asyncio
async def test_search_trims_whitespace(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "search-trim", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    await _item(client, headers, name="Nitrile gloves")
    await _item(client, headers, name="Paper towels")

    assert await _item_names(client, headers, " gloves ") == ["Nitrile gloves"]
    assert await _item_names(client, headers, "   ") == ["Nitrile gloves", "Paper towels"]
