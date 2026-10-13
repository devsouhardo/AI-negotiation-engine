"""The import validation report: status, counts, reasons, and the rejected CSV."""

import csv
import hashlib
import io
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
from app.models.import_run import ImportRun
from app.models.job import Job
from app.models.tenant import Tenant
from app.services.import_report import rejected_csv, report
from app.services.import_tabular import (
    REASON_MISSING_SUPPLIER,
    REASON_UNIT_PRICE_NOT_NUMERIC,
    run_import,
)
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.rls.probe import create_probe_role, drop_probe_role, probe_url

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


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Import report {label} {suffix}",
        auth_org_id=f"import-report-{label}-{suffix}",
        slug=f"import-report-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings) -> AsyncIterator[None]:
    """Use an ordinary NOSUPERUSER/NOBYPASSRLS role to prove RLS isolation."""

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for import report RLS tests")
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
        pytest.skip("DATABASE_URL_TEST is required for import report RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


@pytest.fixture
def storage(app: FastAPI) -> Storage:
    client = Storage(
        endpoint=os.environ.get("STORAGE_ENDPOINT", "http://localhost:9000"),
        bucket=os.environ.get("STORAGE_BUCKET", "apron-test"),
        access_key=os.environ.get("STORAGE_ACCESS_KEY", "apron"),
        secret_key=os.environ.get("STORAGE_SECRET_KEY", "apronapron"),
    )
    app.dependency_overrides[get_storage] = lambda: client
    return client


async def _document(
    db: AsyncSession, storage: Storage, tenant: Tenant, fixture_name: str
) -> Document:
    data = (FIXTURES / fixture_name).read_bytes()
    key = f"t/{tenant.id}/doc/{uuid4()}/{fixture_name}"
    storage.put_bytes(key, data, "text/csv")
    async with with_tenant(db, tenant.id):
        document = Document.new(
            tenant_id=tenant.id,
            storage_key=key,
            filename=fixture_name,
            mime="text/csv",
            size=len(data),
            sha256=hashlib.sha256(data + tenant.id.bytes).hexdigest(),
        )
        db.add(document)
        await db.flush()
    return document


async def _mapping(db: AsyncSession, tenant: Tenant) -> ImportMapping:
    async with with_tenant(db, tenant.id):
        mapping = ImportMapping.new(
            tenant_id=tenant.id,
            name=f"po {uuid4().hex[:8]}",
            template="po",
            column_map=_PO_COLUMN_MAP,
            tax_convention="exclusive",
        )
        db.add(mapping)
        await db.flush()
    return mapping


async def _run(
    db: AsyncSession, tenant: Tenant, document: Document, mapping: ImportMapping
) -> ImportRun:
    async with with_tenant(db, tenant.id):
        run = ImportRun.new(tenant_id=tenant.id, document_id=document.id, mapping_id=mapping.id)
        db.add(run)
        await db.flush()
    return run


async def _completed_run(
    db: AsyncSession, storage: Storage, tenant: Tenant, fixture_name: str
) -> ImportRun:
    document = await _document(db, storage, tenant, fixture_name)
    mapping = await _mapping(db, tenant)
    run = await _run(db, tenant, document, mapping)
    async with with_tenant(db, tenant.id):
        await run_import(db, run.id)
    return run


async def _committed_import_run(engine: AsyncEngine, tenant: Tenant) -> ImportRun:
    """Insert a document, mapping and import run committed outside the test transaction."""

    async with (
        AsyncSession(bind=engine, expire_on_commit=False) as admin,
        with_tenant(admin, tenant.id),
    ):
        document = Document.new(
            tenant_id=tenant.id,
            storage_key=f"t/{tenant.id}/doc/{uuid4()}/cross.csv",
            filename="cross.csv",
            mime="text/csv",
            size=1,
            sha256=hashlib.sha256(b"cross").hexdigest(),
        )
        admin.add(document)
        await admin.flush()
        mapping = ImportMapping.new(
            tenant_id=tenant.id,
            name=f"cross {uuid4().hex[:8]}",
            template="po",
            column_map=_PO_COLUMN_MAP,
            tax_convention="exclusive",
        )
        admin.add(mapping)
        await admin.flush()
        run = ImportRun.new(tenant_id=tenant.id, document_id=document.id, mapping_id=mapping.id)
        admin.add(run)
        await admin.flush()
    return run


async def _committed_tenant(engine: AsyncEngine, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Import report {label} {suffix}",
        auth_org_id=f"import-report-{label}-{suffix}",
        slug=f"import-report-{label}-{suffix}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add(tenant)
        await admin.commit()
    return tenant


@pytest.mark.asyncio
async def test_report_counts_match_import_rows(db: AsyncSession, storage: Storage) -> None:
    tenant = await _tenant(db, "counts")
    run = await _completed_run(db, storage, tenant, "import_netsuite_po_three_bad.csv")

    async with with_tenant(db, tenant.id):
        result = await report(db, run)

    assert result.counts == {"rows": 12, "inserted": 9, "updated": 0, "skipped": 0, "rejected": 3}
    # The mapping's template: a purchase order import is a price source, an item list is not.
    assert result.template == "po"


async def test_reimport_report_counts_skipped_rows(db: AsyncSession, storage: Storage) -> None:
    """A re-import skips every accepted row without writing an import row for it."""

    tenant = await _tenant(db, "reimport-counts")
    document = await _document(db, storage, tenant, "import_netsuite_po_three_bad.csv")
    mapping = await _mapping(db, tenant)
    first = await _run(db, tenant, document, mapping)
    async with with_tenant(db, tenant.id):
        await run_import(db, first.id)
    second = await _run(db, tenant, document, mapping)
    async with with_tenant(db, tenant.id):
        await run_import(db, second.id)
        result = await report(db, second)

    assert result.counts == {"rows": 12, "inserted": 0, "updated": 0, "skipped": 9, "rejected": 3}


@pytest.mark.asyncio
async def test_status_reflects_job_state(db: AsyncSession, storage: Storage) -> None:
    tenant = await _tenant(db, "status")
    document = await _document(db, storage, tenant, "import_netsuite_po.csv")
    mapping = await _mapping(db, tenant)
    run = await _run(db, tenant, document, mapping)

    async with with_tenant(db, tenant.id):
        queued = await report(db, run)
        assert queued.status == "queued"

        job = Job.new(
            name="import_tabular",
            payload={"import_run_id": str(run.id)},
            idempotency_key=f"import:{document.id}:{mapping.id}:{uuid4().hex[:8]}",
            tenant_id=tenant.id,
        )
        db.add(job)
        await db.flush()
        job.status = "dead"
        run.job_id = job.id
        run.status = "running"
        await db.flush()

        mirrored = await report(db, run)

    assert mirrored.status == "dead"


@pytest.mark.asyncio
async def test_unparseable_file_reports_failed_with_reason(
    db: AsyncSession, storage: Storage
) -> None:
    """The job finishes (done) but the run failed to parse: the report says failed, and why."""

    tenant = await _tenant(db, "unparseable")
    garbage = bytes([0x81, 0x8D, 0x90, 0x9D]) * 20
    key = f"t/{tenant.id}/doc/{uuid4()}/garbage.csv"
    storage.put_bytes(key, garbage, "text/csv")
    async with with_tenant(db, tenant.id):
        document = Document.new(
            tenant_id=tenant.id,
            storage_key=key,
            filename="garbage.csv",
            mime="text/csv",
            size=len(garbage),
            sha256=hashlib.sha256(garbage + tenant.id.bytes).hexdigest(),
        )
        db.add(document)
        await db.flush()
    mapping = await _mapping(db, tenant)
    run = await _run(db, tenant, document, mapping)

    async with with_tenant(db, tenant.id):
        job = Job.new(
            name="import_tabular",
            payload={"import_run_id": str(run.id)},
            idempotency_key=f"import:{document.id}:{mapping.id}:{uuid4().hex[:8]}",
            tenant_id=tenant.id,
        )
        db.add(job)
        await db.flush()
        run.job_id = job.id
        await db.flush()
        await run_import(db, run.id)
        job.status = "done"
        await db.flush()
        result = await report(db, run)

    assert result.status == "failed"
    assert result.error


@pytest.mark.asyncio
async def test_by_reason_aggregation(db: AsyncSession, storage: Storage) -> None:
    tenant = await _tenant(db, "reason")
    run = await _completed_run(db, storage, tenant, "import_netsuite_po_three_bad.csv")

    async with with_tenant(db, tenant.id):
        result = await report(db, run)

    assert result.by_reason == {
        REASON_MISSING_SUPPLIER: 1,
        REASON_UNIT_PRICE_NOT_NUMERIC: 2,
    }


@pytest.mark.asyncio
async def test_rejected_csv_contains_original_columns_plus_reason(
    db: AsyncSession, storage: Storage
) -> None:
    tenant = await _tenant(db, "csv")
    run = await _completed_run(db, storage, tenant, "import_netsuite_po_three_bad.csv")

    async with with_tenant(db, tenant.id):
        chunks = [chunk async for chunk in rejected_csv(db, run)]

    rows = list(csv.reader(io.StringIO("".join(chunks))))
    header, data_rows = rows[0], rows[1:]

    assert header == [
        "PO Number",
        "Order Date",
        "Vendor",
        "Vendor SKU",
        "Description",
        "Qty",
        "Rate",
        "Currency",
        "reason",
    ]
    assert len(data_rows) == 3
    reasons_by_po = {row[0]: row[-1] for row in data_rows}
    assert reasons_by_po == {
        "PO-7002": REASON_MISSING_SUPPLIER,
        "PO-7006": REASON_UNIT_PRICE_NOT_NUMERIC,
        "PO-7009": REASON_UNIT_PRICE_NOT_NUMERIC,
    }


@pytest.mark.asyncio
async def test_rejected_csv_empty_when_no_rejections(db: AsyncSession, storage: Storage) -> None:
    tenant = await _tenant(db, "clean")
    run = await _completed_run(db, storage, tenant, "import_netsuite_po.csv")

    async with with_tenant(db, tenant.id):
        chunks = [chunk async for chunk in rejected_csv(db, run)]

    rows = list(csv.reader(io.StringIO("".join(chunks))))
    assert rows == [
        [
            "PO Number",
            "Order Date",
            "Vendor",
            "Vendor SKU",
            "Description",
            "Qty",
            "Rate",
            "Currency",
            "reason",
        ]
    ]


@pytest.mark.asyncio
async def test_cross_tenant_404(  # noqa: PLR0913, PLR0917 -- RLS fixture wiring
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    del db
    tenant_a = await _committed_tenant(engine, "cross-a")
    tenant_b = await _committed_tenant(engine, "cross-b")
    run = await _committed_import_run(engine, tenant_a)
    headers_b = auth_headers(tenant_b.id, "buyer", org_id=tenant_b.auth_org_id)

    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = app.dependency_overrides[get_session]
        app.dependency_overrides[get_session] = lambda: probe
        try:
            response = await client.get(f"/imports/{run.id}", headers=headers_b)
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404


COVERS = [
    "GET /imports/{import_run_id}",
]
