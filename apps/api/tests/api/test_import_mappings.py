"""Import mapping API: creation, validation and tenant isolation tests."""

import os
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.integrations.storage import Storage, get_storage
from app.models.document import Document
from app.models.import_mapping import ImportMapping
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.rls.probe import create_probe_role, drop_probe_role, probe_url

FIXTURES = Path(__file__).parents[1] / "fixtures" / "tabular"

_PO_COLUMN_MAP = {
    "po_number": "PO Number",
    "ordered_at": "Date",
    "supplier_name": "Vendor",
    "description": "Description",
    "quantity": "Qty",
    "unit_price": "Rate",
    "currency": "Currency",
}


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Import mappings {label} {suffix}",
        auth_org_id=f"import-mappings-{label}-{suffix}",
        slug=f"import-mappings-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


async def _committed_tenants(engine: AsyncEngine, label: str) -> tuple[Tenant, Tenant]:
    """Commit tenants on an admin connection so the RLS probe can see them."""

    suffix = uuid4().hex[:8]
    first = Tenant.new(
        name=f"Import mappings {label} A {suffix}",
        auth_org_id=f"import-mappings-{label}-a-{suffix}",
        slug=f"import-mappings-{label}-a-{suffix}",
    )
    second = Tenant.new(
        name=f"Import mappings {label} B {suffix}",
        auth_org_id=f"import-mappings-{label}-b-{suffix}",
        slug=f"import-mappings-{label}-b-{suffix}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add_all((first, second))
        await admin.commit()
    return first, second


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings) -> AsyncIterator[None]:
    """Use an ordinary NOSUPERUSER/NOBYPASSRLS role to prove RLS isolation."""

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for import mapping RLS tests")
    admin_url = str(settings.DATABASE_URL_TEST_MIGRATE or database_url)
    await create_probe_role(admin_url)
    try:
        yield
    finally:
        await drop_probe_role(admin_url)


@pytest.fixture
async def probe_engine(settings: Settings, _probe_role: None) -> AsyncIterator[AsyncEngine]:
    """Connect as the probe role for the cross-tenant isolation proof."""

    del _probe_role
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for import mapping RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


@pytest.fixture
def storage(app: FastAPI) -> Storage:
    storage = Storage(
        endpoint=os.environ.get("STORAGE_ENDPOINT", "http://localhost:9000"),
        bucket=os.environ.get("STORAGE_BUCKET", "apron-test"),
        access_key=os.environ.get("STORAGE_ACCESS_KEY", "apron"),
        secret_key=os.environ.get("STORAGE_SECRET_KEY", "apronapron"),
    )
    app.dependency_overrides[get_storage] = lambda: storage
    return storage


@pytest.mark.asyncio
async def test_create_valid_po_mapping_201(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create")

    response = await client.post(
        "/import-mappings",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={
            "name": "NetSuite PO",
            "template": "po",
            "column_map": _PO_COLUMN_MAP,
            "tax_convention": "exclusive",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "NetSuite PO"
    assert body["template"] == "po"
    assert body["column_map"] == _PO_COLUMN_MAP

    async with with_tenant(db, tenant.id):
        row = await db.scalar(select(ImportMapping).where(ImportMapping.id == body["id"]))
    assert row is not None


@pytest.mark.asyncio
async def test_create_without_tax_convention_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "no-tax")

    response = await client.post(
        "/import-mappings",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"name": "No tax", "template": "po", "column_map": _PO_COLUMN_MAP},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_create_invalid_mapping_422_with_details(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "invalid")

    response = await client.post(
        "/import-mappings",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={
            "name": "Incomplete",
            "template": "po",
            "column_map": {"po_number": "PO Number"},
            "tax_convention": "exclusive",
        },
    )

    assert response.status_code == 422
    body = response.json()
    assert body["type"] == "mapping_invalid"
    assert body["extensions"]["missing_required"]


@pytest.mark.asyncio
async def test_buyer_cannot_create_403(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "buyer")

    response = await client.post(
        "/import-mappings",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={
            "name": "Buyer attempt",
            "template": "po",
            "column_map": _PO_COLUMN_MAP,
            "tax_convention": "exclusive",
        },
    )

    assert response.status_code == 403
    assert response.json()["type"] == "forbidden"


@pytest.mark.asyncio
async def test_duplicate_name_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "duplicate")
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    body = {
        "name": "Dup mapping",
        "template": "po",
        "column_map": _PO_COLUMN_MAP,
        "tax_convention": "exclusive",
    }

    first = await client.post("/import-mappings", headers=headers, json=body)
    second = await client.post("/import-mappings", headers=headers, json=body)

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["type"] == "duplicate_name"


@pytest.mark.asyncio
async def test_cross_tenant_get_404(  # noqa: PLR0913, PLR0917 -- RLS fixture wiring
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    del db
    tenant_a, tenant_b = await _committed_tenants(engine, "cross")
    headers_a = auth_headers(tenant_a.id, "admin", org_id=tenant_a.auth_org_id)
    headers_b = auth_headers(tenant_b.id, "admin", org_id=tenant_b.auth_org_id)

    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = app.dependency_overrides[get_session]
        app.dependency_overrides[get_session] = lambda: probe
        try:
            created = await client.post(
                "/import-mappings",
                headers=headers_a,
                json={
                    "name": "Tenant A mapping",
                    "template": "po",
                    "column_map": _PO_COLUMN_MAP,
                    "tax_convention": "exclusive",
                },
            )
            assert created.status_code == 201
            mapping_id = created.json()["id"]

            response = await client.get(
                f"/import-mappings/{mapping_id}",
                headers=headers_b,
            )
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_validate_against_document(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    tenant = await _tenant(db, "validate")
    csv_bytes = (FIXTURES / "netsuite_po_export.csv").read_bytes()
    key = f"t/{tenant.id}/doc/{uuid4()}/netsuite_po_export.csv"
    storage.put_bytes(key, csv_bytes, "text/csv")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    async with with_tenant(db, tenant.id):
        document = Document.new(
            tenant_id=tenant.id,
            storage_key=key,
            filename="netsuite_po_export.csv",
            mime="text/csv",
            size=len(csv_bytes),
            sha256="b" * 64,
        )
        db.add(document)
        await db.flush()

    ok_response = await client.post(
        f"/import-mappings/validate?document_id={document.id}",
        headers=headers,
        json={
            "template": "po",
            "column_map": _PO_COLUMN_MAP,
            "tax_convention": "exclusive",
        },
    )

    assert ok_response.status_code == 200
    assert ok_response.json()["ok"] is True

    bad_response = await client.post(
        f"/import-mappings/validate?document_id={document.id}",
        headers=headers,
        json={
            "template": "po",
            "column_map": {**_PO_COLUMN_MAP, "unit_price": "Nope"},
            "tax_convention": "exclusive",
        },
    )

    assert bad_response.status_code == 200
    assert bad_response.json()["ok"] is False


COVERS = [
    "GET /import-mappings/{mapping_id}",
    "POST /import-mappings",
    "POST /import-mappings/validate",
]
