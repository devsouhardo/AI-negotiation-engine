"""Supplier and supplier-contact API tests."""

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
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import create_probe_role, drop_probe_role, probe_url


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings, engine: AsyncEngine) -> AsyncIterator[None]:
    """Use an ordinary role for the endpoint's cross-tenant isolation proof."""

    del engine
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for supplier RLS tests")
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
        pytest.skip("DATABASE_URL_TEST is required for supplier RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID) -> Tenant:
    """Create a tenant using the shared factory helper without a new fixture."""

    tenant = Tenant(
        id=tenant_id,
        name=f"Supplier {label}",
        slug=f"supplier-{label}",
        auth_org_id=f"org-supplier-{label}",
        ingest_key=f"supplier-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


@pytest.mark.asyncio
async def test_create_supplier_defaults_do_not_cite_true(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create", TenantIds.first)

    response = await client.post(
        "/suppliers",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"name": "Apex Packaging Default"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["do_not_cite"] is True
    assert body["score"] is None


@pytest.mark.asyncio
async def test_duplicate_normalized_name_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "duplicate", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    first = await client.post(
        "/suppliers", headers=headers, json={"name": "Apex Packaging Duplicate"}
    )
    second = await client.post(
        "/suppliers", headers=headers, json={"name": "apex packaging duplicate."}
    )

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["type"] == "supplier_exists"
    assert first.json()["id"] in second.json()["detail"]


@pytest.mark.asyncio
async def test_list_search_by_name_and_contact_email(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "search", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    meridian = await client.post(
        "/suppliers", headers=headers, json={"name": "Meridian Foods Search"}
    )
    apex = await client.post("/suppliers", headers=headers, json={"name": "Apex Packaging Search"})
    assert meridian.status_code == 201
    assert apex.status_code == 201

    contact = await client.post(
        f"/suppliers/{apex.json()['id']}/contacts",
        headers=headers,
        json={"email": "quotes@apexpack.example"},
    )
    assert contact.status_code == 201

    by_name = await client.get("/suppliers?q=meridian", headers=headers)
    by_email = await client.get("/suppliers?q=quotes@", headers=headers)

    assert by_name.status_code == 200
    assert by_name.json()["total"] == 1
    assert [item["name"] for item in by_name.json()["items"]] == ["Meridian Foods Search"]
    assert by_email.status_code == 200
    assert by_email.json()["total"] == 1
    assert [item["name"] for item in by_email.json()["items"]] == ["Apex Packaging Search"]


@pytest.mark.asyncio
async def test_list_limit_over_200_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "limit", TenantIds.first)

    response = await client.get(
        "/suppliers?limit=201",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_overlong_name_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "long-name", TenantIds.first)

    response = await client.post(
        "/suppliers",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"name": "A" * 201},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_patch_do_not_cite_requires_admin(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "patch-cite", TenantIds.first)
    buyer_headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    admin_headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    created = await client.post(
        "/suppliers", headers=buyer_headers, json={"name": "Apex Packaging Cite"}
    )
    supplier_id = created.json()["id"]

    denied = await client.patch(
        f"/suppliers/{supplier_id}", headers=buyer_headers, json={"do_not_cite": False}
    )
    updated = await client.patch(
        f"/suppliers/{supplier_id}", headers=admin_headers, json={"do_not_cite": False}
    )

    assert denied.status_code == 403
    assert denied.json()["type"] == "forbidden"
    assert updated.status_code == 200
    async with with_tenant(db, tenant.id):
        audit = await db.scalar(
            select(AuditLog).where(
                AuditLog.action == "supplier.update",
                AuditLog.entity_id == UUID(supplier_id),
            )
        )
    assert audit is not None
    assert audit.before is not None and audit.before["do_not_cite"] is True
    assert audit.after is not None and audit.after["do_not_cite"] is False


@pytest.mark.asyncio
async def test_buyer_cannot_create_supplier_with_do_not_cite_false(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create-cite-buyer", TenantIds.first)

    response = await client.post(
        "/suppliers",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"name": "Apex Packaging", "do_not_cite": False},
    )

    assert response.status_code == 403
    assert response.json()["type"] == "forbidden"


@pytest.mark.asyncio
async def test_admin_can_create_supplier_with_do_not_cite_false(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create-cite-admin", TenantIds.first)

    response = await client.post(
        "/suppliers",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"name": "Apex Packaging", "do_not_cite": False},
    )

    assert response.status_code == 201
    assert response.json()["do_not_cite"] is False


@pytest.mark.asyncio
async def test_supplier_name_is_trimmed_on_create_and_update(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "trim-name", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    created = await client.post("/suppliers", headers=headers, json={"name": "  QA   Pad b1  "})
    updated = await client.patch(
        f"/suppliers/{created.json()['id']}", headers=headers, json={"name": " Renamed\tCo  "}
    )
    blank = await client.post("/suppliers", headers=headers, json={"name": "   "})

    assert created.json()["name"] == "QA Pad b1"
    assert updated.json()["name"] == "Renamed Co"
    assert blank.status_code == 422


@pytest.mark.asyncio
async def test_patch_score_rejected_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "patch-score", TenantIds.first)
    created = await client.post(
        "/suppliers",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"name": "Apex Packaging Score"},
    )

    response = await client.patch(
        f"/suppliers/{created.json()['id']}",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"score": 50},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_contact_create_lowercases_and_dedupes(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "contact", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await client.post(
        "/suppliers", headers=headers, json={"name": "Apex Packaging Contact"}
    )
    supplier_id = supplier.json()["id"]

    first = await client.post(
        f"/suppliers/{supplier_id}/contacts",
        headers=headers,
        json={"email": " J.Moreno@Apexpack.example "},
    )
    second = await client.post(
        f"/suppliers/{supplier_id}/contacts",
        headers=headers,
        json={"email": "j.moreno@apexpack.example"},
    )

    assert first.status_code == 201
    assert first.json()["email"] == "j.moreno@apexpack.example"
    assert second.status_code == 409
    assert second.json()["type"] == "contact_exists"


@pytest.mark.asyncio
async def test_cross_tenant_get_404(
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    token = uuid4().hex[:10]
    tenant_a = Tenant.new(
        f"Supplier Cross A {token}",
        f"org-supplier-cross-a-{token}",
        slug=f"supplier-cross-a-{token}",
    )
    tenant_b = Tenant.new(
        f"Supplier Cross B {token}",
        f"org-supplier-cross-b-{token}",
        slug=f"supplier-cross-b-{token}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add_all((tenant_a, tenant_b))
        await admin.commit()

    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = app.dependency_overrides[get_session]
        app.dependency_overrides[get_session] = lambda: probe
        try:
            created = await client.post(
                "/suppliers",
                headers=auth_headers(tenant_a.id, "admin", org_id=tenant_a.auth_org_id),
                json={"name": "Apex Packaging"},
            )
            response = await client.get(
                f"/suppliers/{created.json()['id']}",
                headers=auth_headers(tenant_b.id, "admin", org_id=tenant_b.auth_org_id),
            )
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


@pytest.mark.asyncio
async def test_rls_policy_exists(db: AsyncSession) -> None:
    policies = {
        row[0]
        for row in (
            await db.execute(
                text(
                    "SELECT policyname FROM pg_policies "
                    "WHERE tablename IN ('supplier', 'supplier_contact')"
                )
            )
        ).all()
    }

    assert "supplier_tenant_isolation" in policies
    assert "supplier_contact_tenant_isolation" in policies


COVERS = [
    "GET /suppliers",
    "GET /suppliers/{supplier_id}",
    "PATCH /suppliers/{supplier_id}",
    "POST /suppliers",
    "POST /suppliers/{supplier_id}/contacts",
]


async def _supplier_names(client: httpx.AsyncClient, headers: dict[str, str], q: str) -> list[str]:
    response = await client.get("/suppliers", headers=headers, params={"q": q})
    assert response.status_code == 200
    return sorted(supplier["name"] for supplier in response.json()["items"])


@pytest.mark.asyncio
async def test_search_percent_is_literal(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "search-literal", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    await client.post("/suppliers", headers=headers, json={"name": "Apex Packaging"})
    await client.post("/suppliers", headers=headers, json={"name": "100% Foods"})

    assert await _supplier_names(client, headers, "%") == ["100% Foods"]
    assert await _supplier_names(client, headers, "_") == []


@pytest.mark.asyncio
async def test_search_trims_whitespace(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "search-trim", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    await client.post("/suppliers", headers=headers, json={"name": "Apex Packaging"})
    await client.post("/suppliers", headers=headers, json={"name": "Meridian Foods"})

    assert await _supplier_names(client, headers, " apex ") == ["Apex Packaging"]
    assert await _supplier_names(client, headers, "   ") == ["Apex Packaging", "Meridian Foods"]
