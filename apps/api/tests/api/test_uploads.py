import hashlib
import os
from collections.abc import Callable
from typing import cast
from uuid import uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.integrations.storage import Storage, get_storage
from app.models.audit import AuditLog
from app.models.document import Document
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

FIXTURE_PDF = b"%PDF-1.4\nAPRON upload fixture\n%%EOF\n"


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Uploads {label} {suffix}",
        auth_org_id=f"uploads-{label}-{suffix}",
        slug=f"uploads-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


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
async def test_presign_returns_url_and_key(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    del storage
    tenant = await _tenant(db, "presign")

    response = await client.post(
        "/uploads",
        json={"filename": "quote.pdf", "mime": "application/pdf", "size": len(FIXTURE_PDF)},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    body = response.json()
    assert str(tenant.id) in body["storage_key"]
    assert body["upload_url"]
    assert body["storage_key"].startswith(f"t/{tenant.id}/doc/")


@pytest.mark.asyncio
async def test_presign_rejects_oversize_413(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    del storage
    tenant = await _tenant(db, "oversize")

    response = await client.post(
        "/uploads",
        json={"filename": "large.pdf", "mime": "application/pdf", "size": 51 * 1024 * 1024},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 413
    assert response.json()["type"] == "upload_too_large"


@pytest.mark.asyncio
async def test_presign_rejects_unknown_mime_415(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    del storage
    tenant = await _tenant(db, "mime")

    response = await client.post(
        "/uploads",
        json={"filename": "image.gif", "mime": "image/gif", "size": 100},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 415
    assert response.json()["type"] == "unsupported_media_type"


async def _supplier(
    client: httpx.AsyncClient,
    tenant: Tenant,
    auth_headers: Callable[..., dict[str, str]],
    name: str = "Apex Master Supply",
) -> dict[str, object]:
    response = await client.post(
        "/suppliers",
        json={"name": name},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )
    assert response.status_code == 201
    return cast("dict[str, object]", response.json())


async def _presign(
    client: httpx.AsyncClient,
    tenant: Tenant,
    auth_headers: Callable[..., dict[str, str]],
) -> dict[str, str]:
    response = await client.post(
        "/uploads",
        json={"filename": "quote.pdf", "mime": "application/pdf", "size": len(FIXTURE_PDF)},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )
    assert response.status_code == 200
    return cast("dict[str, str]", response.json())


async def _put_fixture(upload_url: str) -> None:
    async with httpx.AsyncClient() as uploader:
        response = await uploader.put(
            upload_url,
            content=FIXTURE_PDF,
            headers={"Content-Type": "application/pdf"},
        )
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_finalize_creates_document(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    tenant = await _tenant(db, "create")
    presigned = await _presign(client, tenant, auth_headers)
    await _put_fixture(presigned["upload_url"])

    response = await client.post(
        "/documents",
        json={"storage_key": presigned["storage_key"], "filename": "quote.pdf"},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["sha256"] == hashlib.sha256(FIXTURE_PDF).hexdigest()
    assert body["status"] == "received"
    assert body["size"] == len(FIXTURE_PDF)
    del storage


@pytest.mark.asyncio
async def test_finalize_records_a_chosen_kind(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """A kind chosen at upload is stored as the buyer's (#772)."""

    tenant = await _tenant(db, "chosen-kind")
    presigned = await _presign(client, tenant, auth_headers)
    await _put_fixture(presigned["upload_url"])

    response = await client.post(
        "/documents",
        json={"storage_key": presigned["storage_key"], "filename": "quote.pdf", "kind": "quote"},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 201
    assert response.json()["kind"] == "quote"
    assert response.json()["meta"]["kind_source"] == "user"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["po", "item_list"])
async def test_finalize_rejects_a_kind_that_does_not_fit_the_file(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    kind: str,
) -> None:
    """A PDF cannot be a PO export or an item list: those import from spreadsheets (#772)."""

    tenant = await _tenant(db, f"kind-mismatch-{kind.replace('_', '-')}")
    presigned = await _presign(client, tenant, auth_headers)
    await _put_fixture(presigned["upload_url"])

    response = await client.post(
        "/documents",
        json={"storage_key": presigned["storage_key"], "filename": "quote.pdf", "kind": kind},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 422
    assert response.json()["type"] == "kind_mime_mismatch"


@pytest.mark.asyncio
async def test_finalize_with_supplier_id_stores_it(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    tenant = await _tenant(db, "with-supplier")
    supplier = await _supplier(client, tenant, auth_headers)
    presigned = await _presign(client, tenant, auth_headers)
    await _put_fixture(presigned["upload_url"])

    response = await client.post(
        "/documents",
        json={
            "storage_key": presigned["storage_key"],
            "filename": "contract.pdf",
            "kind": "contract",
            "supplier_id": supplier["id"],
        },
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 201
    assert response.json()["supplier_id"] == supplier["id"]
    assert response.json()["supplier_match"] == "buyer"
    del storage


@pytest.mark.asyncio
async def test_finalize_cross_tenant_supplier_id_404(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    owner = await _tenant(db, "supplier-owner")
    caller = await _tenant(db, "supplier-caller")
    supplier = await _supplier(client, owner, auth_headers)
    presigned = await _presign(client, caller, auth_headers)
    await _put_fixture(presigned["upload_url"])

    response = await client.post(
        "/documents",
        json={
            "storage_key": presigned["storage_key"],
            "filename": "contract.pdf",
            "supplier_id": supplier["id"],
        },
        headers=auth_headers(caller.id, "buyer", org_id=caller.auth_org_id),
    )

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"
    del storage


@pytest.mark.asyncio
async def test_first_document_pins_the_region(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    """Region is a week-1 decision: once a document is ingested it cannot move."""

    tenant = await _tenant(db, "region")
    admin = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    assert (await client.get("/settings", headers=admin)).json()["region_locked"] is False
    presigned = await _presign(client, tenant, auth_headers)
    await _put_fixture(presigned["upload_url"])

    created = await client.post(
        "/documents",
        json={"storage_key": presigned["storage_key"], "filename": "quote.pdf"},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert created.status_code == 201
    assert (await client.get("/settings", headers=admin)).json()["region_locked"] is True
    moved = await client.put("/settings", headers=admin, json={"region": "eu"})
    assert moved.status_code == 409
    del storage


@pytest.mark.asyncio
async def test_finalize_missing_object_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    del storage
    tenant = await _tenant(db, "missing")
    key = f"t/{tenant.id}/doc/{uuid4()}/missing.pdf"

    response = await client.post(
        "/documents",
        json={"storage_key": key, "filename": "missing.pdf"},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 409
    assert response.json()["type"] == "upload_incomplete"


@pytest.mark.asyncio
async def test_finalize_duplicate_returns_existing_200(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    tenant = await _tenant(db, "duplicate")
    presigned = await _presign(client, tenant, auth_headers)
    await _put_fixture(presigned["upload_url"])
    body = {"storage_key": presigned["storage_key"], "filename": "quote.pdf"}
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    first = await client.post("/documents", json=body, headers=headers)
    second = await client.post("/documents", json=body, headers=headers)

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    async with with_tenant(db, tenant.id):
        assert (
            await db.scalar(
                select(func.count()).select_from(Document).where(Document.tenant_id == tenant.id)
            )
            == 1
        )
    del storage


@pytest.mark.asyncio
async def test_finalize_foreign_tenant_key_404(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    tenant = await _tenant(db, "foreign-owner")
    other = await _tenant(db, "foreign-caller")
    key = f"t/{tenant.id}/doc/{uuid4()}/foreign.pdf"
    storage.put_bytes(key, FIXTURE_PDF, "application/pdf")

    response = await client.post(
        "/documents",
        json={"storage_key": key, "filename": "foreign.pdf"},
        headers=auth_headers(other.id, "buyer", org_id=other.auth_org_id),
    )

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"
    del storage


@pytest.mark.asyncio
async def test_finalize_writes_audit_row(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    tenant = await _tenant(db, "audit")
    presigned = await _presign(client, tenant, auth_headers)
    await _put_fixture(presigned["upload_url"])

    response = await client.post(
        "/documents",
        json={"storage_key": presigned["storage_key"], "filename": "quote.pdf"},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 201
    async with with_tenant(db, tenant.id):
        row = await db.scalar(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant.id,
                AuditLog.action == "document.created",
            )
        )
    assert row is not None
    del storage


@pytest.mark.asyncio
async def test_unauthenticated_401(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/uploads",
        json={"filename": "quote.pdf", "mime": "application/pdf", "size": 100},
    )

    assert response.status_code == 401


COVERS = [
    "GET /settings",
    "POST /documents",
    "POST /uploads",
    "PUT /settings",
]
