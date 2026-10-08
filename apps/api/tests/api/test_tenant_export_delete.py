"""Tenant archive, deletion ordering, and authorization API tests."""

import hashlib
import io
import json
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from uuid import uuid4

import app.jobs.tenant_delete as delete_job
import app.jobs.tenant_export as export_job
import httpx
import pytest
from app.db.base import Base
from app.db.guard import tenant_tables
from app.db.tenant import with_tenant
from app.integrations.storage import ObjectInfo, get_storage
from app.jobs.tenant_delete import tenant_delete
from app.jobs.tenant_export import tenant_export
from app.models.document import Document
from app.models.evidence import Evidence
from app.models.import_mapping import ImportMapping
from app.models.import_run import ImportRun
from app.models.price_observation import PriceObservation
from app.models.site import Site
from app.models.tenant import AppUser, Membership, Tenant
from app.models.tenant_export import TenantDeletionLog, TenantExport
from app.services import import_tabular
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

FIXTURES = Path(__file__).parents[1] / "fixtures" / "tabular"
_PO_COLUMN_MAP = {
    "po_number": "PO Number",
    "ordered_at": "Order Date",
    "supplier_name": "Vendor",
    "supplier_sku": "Vendor SKU",
    "description": "Description",
    "quantity": "Qty",
    "unit_price": "Rate",
    "currency": "Currency",
}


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


async def _imported_tenant(db: AsyncSession, storage: FakeStorage, label: str) -> Tenant:
    """A tenant with one PO import applied: suppliers, items and price history."""

    tenant = await _tenant(db, label)
    data = (FIXTURES / "import_netsuite_po.csv").read_bytes()
    key = f"t/{tenant.id}/doc/{uuid4()}/import_netsuite_po.csv"
    storage.objects[key] = data
    async with with_tenant(db, tenant.id):
        document = Document.new(
            tenant_id=tenant.id,
            storage_key=key,
            filename="import_netsuite_po.csv",
            mime="text/csv",
            size=len(data),
            sha256=hashlib.sha256(data + tenant.id.bytes).hexdigest(),
        )
        mapping = ImportMapping.new(
            tenant_id=tenant.id,
            name=f"po {uuid4().hex[:8]}",
            template="po",
            column_map=_PO_COLUMN_MAP,
            tax_convention="exclusive",
        )
        db.add_all([document, mapping])
        await db.flush()
        run = ImportRun.new(tenant_id=tenant.id, document_id=document.id, mapping_id=mapping.id)
        db.add(run)
        await db.flush()
        summary = await import_tabular.run_import(db, run.id)
        # A cited observation: the evidence delete guard (0235) refuses to drop
        # it while the evidence row exists.
        observation_id = await db.scalar(select(PriceObservation.id).limit(1))
        assert observation_id is not None
        db.add(
            Evidence.new(
                tenant_id=tenant.id,
                source_type="price_observation",
                source_id=observation_id,
                quoted_text="Nitrile gloves, 12.40 per box",
            )
        )
        await db.flush()
    assert summary.inserted > 0
    return tenant


async def _remaining_rows(db: AsyncSession, tenant: Tenant) -> dict[str, int]:
    """Rows still carrying the tenant id, except the job queue and audit trail."""

    kept = {"job", "audit_log"}
    remaining: dict[str, int] = {}
    async with with_tenant(db, tenant.id):
        for table in Base.metadata.sorted_tables:
            if table.name not in tenant_tables() or table.name in kept:
                continue
            count = await db.scalar(
                select(func.count()).select_from(table).where(table.c.tenant_id == tenant.id)
            )
            if count:
                remaining[table.name] = int(count)
    return remaining


@pytest.fixture
def storage(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> FakeStorage:
    fake = FakeStorage()
    monkeypatch.setattr(export_job, "_storage_from_settings", lambda: cast("object", fake))
    monkeypatch.setattr(delete_job, "_storage_from_settings", lambda: cast("object", fake))
    monkeypatch.setattr(import_tabular, "_storage_client", lambda: cast("object", fake))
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


async def _member(db: AsyncSession, label: str, *tenants: Tenant) -> AppUser:
    """One person with a buyer membership in each of ``tenants``."""

    suffix = uuid4().hex[:8]
    user = AppUser(
        id=uuid4(),
        auth_user_id=f"offboard-{label}-{suffix}",
        email=f"{label}-{suffix}@example.test",
    )
    db.add(user)
    await db.flush()
    await db.commit()
    for tenant in tenants:
        async with with_tenant(db, tenant.id):
            db.add(Membership(id=uuid4(), tenant_id=tenant.id, user_id=user.id, role="buyer"))
            await db.flush()
    return user


async def _user_exists(db: AsyncSession, user: AppUser) -> bool:
    return await db.scalar(select(func.count()).where(AppUser.id == user.id)) == 1


async def test_delete_removes_users_with_no_other_membership(
    db: AsyncSession, storage: FakeStorage
) -> None:
    """The DPA promises deletion of people too, not just the tenant's rows (#581)."""

    tenant = await _tenant(db, "people")
    user = await _member(db, "only-here", tenant)
    await _completed_export(db, tenant)

    await tenant_delete(db, {"tenant_id": str(tenant.id)})

    assert not await _user_exists(db, user)
    log = await db.scalar(
        select(TenantDeletionLog).where(TenantDeletionLog.tenant_slug == tenant.slug)
    )
    assert log is not None
    assert log.row_counts["app_user"] == 1
    del storage


async def test_delete_keeps_user_with_membership_in_another_tenant(
    db: AsyncSession, storage: FakeStorage
) -> None:
    """Under RLS the job sees only its own tenant's memberships; the person stays (#581)."""

    leaving = await _tenant(db, "leaving")
    staying = await _tenant(db, "staying")
    user = await _member(db, "both", leaving, staying)
    await _completed_export(db, leaving)

    await tenant_delete(db, {"tenant_id": str(leaving.id)})

    async with with_tenant(db, staying.id):
        assert await db.scalar(select(Membership).where(Membership.user_id == user.id))
    assert await _user_exists(db, user)
    del storage


async def test_delete_tenant_with_imported_purchase_orders(
    db: AsyncSession, storage: FakeStorage
) -> None:
    tenant = await _imported_tenant(db, storage, "imported")
    await tenant_export(db, {"tenant_id": str(tenant.id)})

    await tenant_delete(db, {"tenant_id": str(tenant.id)})

    assert await _remaining_rows(db, tenant) == {}
    assert await db.scalar(select(Tenant).where(Tenant.id == tenant.id)) is None
    log = await db.scalar(
        select(TenantDeletionLog).where(TenantDeletionLog.tenant_slug == tenant.slug)
    )
    assert log is not None
    assert log.row_counts["price_observation"] > 0


async def test_failed_delete_keeps_storage_objects(
    db: AsyncSession, storage: FakeStorage, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "db-fails")
    await _completed_export(db, tenant)
    keys = (f"tenants/{tenant.id}/document.pdf", f"t/{tenant.id}/doc/1/upload.csv")
    for key in keys:
        storage.objects[key] = b"kept"

    async def _fail(*_: object) -> dict[str, int]:
        raise RuntimeError("database step failed")

    monkeypatch.setattr(delete_job, "_delete_rows", _fail)
    with pytest.raises(RuntimeError, match="database step failed"):
        await tenant_delete(db, {"tenant_id": str(tenant.id)})

    assert all(key in storage.objects for key in keys)


async def test_delete_removes_upload_prefix(db: AsyncSession, storage: FakeStorage) -> None:
    tenant = await _tenant(db, "uploads")
    other = await _tenant(db, "uploads-other")
    await _completed_export(db, tenant)
    storage.objects[f"t/{tenant.id}/doc/1/upload.csv"] = b"upload"
    storage.objects[f"t/{other.id}/doc/1/upload.csv"] = b"other tenant"

    await tenant_delete(db, {"tenant_id": str(tenant.id)})

    assert not [key for key in storage.objects if key.startswith(f"t/{tenant.id}/")]
    assert f"t/{other.id}/doc/1/upload.csv" in storage.objects
    log = await db.scalar(
        select(TenantDeletionLog).where(TenantDeletionLog.tenant_slug == tenant.slug)
    )
    assert log is not None
    assert log.object_count == 1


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
