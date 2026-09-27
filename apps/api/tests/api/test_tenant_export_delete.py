"""Tenant archive, deletion ordering, and authorization API tests."""

import hashlib
import io
import json
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import uuid4

import app.jobs.tenant_delete as delete_job
import app.jobs.tenant_export as export_job
import httpx
import pytest
from app.db.tenant import with_tenant
from app.integrations.storage import ObjectInfo, get_storage
from app.jobs.tenant_delete import tenant_delete
from app.jobs.tenant_export import tenant_export
from app.models.site import Site
from app.models.tenant import Tenant
from app.models.tenant_export import TenantDeletionLog, TenantExport
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class FakeStorage:
    """Small in-memory S3 stand-in for archive and deletion assertions."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.presigned: list[tuple[str, int]] = []

    def head(self, key: str) -> ObjectInfo | None:
        body = self.objects.get(key)
        return None if body is None else ObjectInfo(size=len(body), mime="application/octet-stream")

    def open_stream(self, key: str) -> object:
        body = self.objects[key]
        return iter((body,))

    def put_bytes(self, key: str, data: bytes, mime: str) -> None:
        del mime
        self.objects[key] = data

    def list_prefix(self, prefix: str) -> object:
        return iter(key for key in list(self.objects) if key.startswith(prefix))

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)

    def presign_get(self, key: str, expires_in: int) -> str:
        self.presigned.append((key, expires_in))
        return f"https://storage.test/{key}"


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Tenant export {label} {suffix}",
        auth_org_id=f"tenant-export-{label}-{suffix}",
        slug=f"tenant-export-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


async def _completed_export(
    db: AsyncSession, tenant: Tenant, *, stale: bool = False
) -> TenantExport:
    async with with_tenant(db, tenant.id):
        row = TenantExport.new(tenant.id)
        row.status = "completed"
        row.storage_key = f"tenants/{tenant.id}/exports/existing.zip"
        row.manifest_sha256 = "a" * 64
        if stale:
            row.created_at = datetime.now(UTC) - timedelta(days=2)
        db.add(row)
        await db.flush()
    return row


async def _export_for_tenant(db: AsyncSession, tenant: Tenant) -> TenantExport | None:
    """Read an export through the same tenant context required by the API."""

    async with with_tenant(db, tenant.id):
        result: TenantExport | None = await db.scalar(
            select(TenantExport)
            .where(TenantExport.tenant_id == tenant.id)
            .order_by(TenantExport.created_at)
        )
        return result


@pytest.fixture
def storage(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> FakeStorage:
    fake = FakeStorage()
    monkeypatch.setattr(export_job, "_storage_from_settings", lambda: cast("object", fake))
    monkeypatch.setattr(delete_job, "_storage_from_settings", lambda: cast("object", fake))
    app.dependency_overrides[get_storage] = lambda: cast("object", fake)
    return fake


async def test_export_contains_every_tenant_table_with_matching_counts(
    db: AsyncSession, storage: FakeStorage
) -> None:
    tenant = await _tenant(db, "tables")
    async with with_tenant(db, tenant.id):
        db.add(Site.new(tenant_id=tenant.id, name="Main", country="US", is_default=True))
        await db.flush()

    await tenant_export(db, {"tenant_id": str(tenant.id)})
    export = await _export_for_tenant(db, tenant)
    assert export is not None
    assert export.status == "completed"
    assert export.storage_key is not None
    archive = zipfile.ZipFile(io.BytesIO(storage.objects[export.storage_key]))
    with archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["row_counts"]["site"] == 1
        for table_name, details in manifest["tables"].items():
            assert archive.read(details["path"]).count(b"\n") == details["row_count"]
            assert table_name in manifest["row_counts"]


async def test_export_manifest_sha256_matches_files(db: AsyncSession, storage: FakeStorage) -> None:
    tenant = await _tenant(db, "hash")
    await tenant_export(db, {"tenant_id": str(tenant.id)})
    export = await _export_for_tenant(db, tenant)
    assert export is not None and export.storage_key is not None
    with zipfile.ZipFile(io.BytesIO(storage.objects[export.storage_key])) as archive:
        manifest_bytes = archive.read("manifest.json")
        manifest = json.loads(manifest_bytes)
        assert export.manifest_sha256 == hashlib.sha256(manifest_bytes).hexdigest()
        for details in manifest["tables"].values():
            assert details["sha256"] == hashlib.sha256(archive.read(details["path"])).hexdigest()


async def test_delete_without_export_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: FakeStorage,
) -> None:
    del storage
    tenant = await _tenant(db, "no-export")
    response = await client.post(
        "/tenant/delete",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"confirm": tenant.slug},
    )
    assert response.status_code == 409
    assert response.json()["type"] == "export_required"


async def test_delete_with_stale_export_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: FakeStorage,
) -> None:
    del storage
    tenant = await _tenant(db, "stale")
    await _completed_export(db, tenant, stale=True)
    response = await client.post(
        "/tenant/delete",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"confirm": tenant.slug},
    )
    assert response.status_code == 409
    assert response.json()["type"] == "export_required"


async def test_delete_wrong_confirmation_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: FakeStorage,
) -> None:
    del storage
    tenant = await _tenant(db, "wrong-confirm")
    response = await client.post(
        "/tenant/delete",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"confirm": "not-the-slug"},
    )
    assert response.status_code == 422
    assert response.json()["type"] == "confirmation_required"


async def test_delete_removes_rows_objects_and_writes_deletion_log(
    db: AsyncSession, storage: FakeStorage
) -> None:
    tenant = await _tenant(db, "delete")
    async with with_tenant(db, tenant.id):
        db.add(Site.new(tenant_id=tenant.id, name="Delete site", country="US"))
        await db.flush()
    await _completed_export(db, tenant)
    storage.objects[f"tenants/{tenant.id}/document.pdf"] = b"document"
    await tenant_delete(db, {"tenant_id": str(tenant.id), "actor_id": str(uuid4())})

    assert f"tenants/{tenant.id}/document.pdf" not in storage.objects
    assert await db.scalar(select(Tenant).where(Tenant.id == tenant.id)) is None
    log = await db.scalar(
        select(TenantDeletionLog).where(TenantDeletionLog.tenant_slug == tenant.slug)
    )
    assert log is not None
    assert log.row_counts["site"] == 1


async def test_other_tenant_unaffected_by_delete(db: AsyncSession, storage: FakeStorage) -> None:
    first = await _tenant(db, "first")
    second = await _tenant(db, "second")
    async with with_tenant(db, second.id):
        db.add(Site.new(tenant_id=second.id, name="Other", country="US"))
        await db.flush()
    await _completed_export(db, first)
    await tenant_delete(db, {"tenant_id": str(first.id)})
    async with with_tenant(db, second.id):
        assert await db.scalar(select(Site).where(Site.tenant_id == second.id)) is not None
    del storage


async def test_buyer_cannot_export_or_delete_403(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: FakeStorage,
) -> None:
    del storage
    tenant = await _tenant(db, "buyer")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    export_response = await client.post("/tenant/export", headers=headers)
    delete_response = await client.post(
        "/tenant/delete", headers=headers, json={"confirm": tenant.slug}
    )
    assert export_response.status_code == 403
    assert delete_response.status_code == 403


COVERS = [
    "POST /tenant/delete",
    "POST /tenant/export",
]
