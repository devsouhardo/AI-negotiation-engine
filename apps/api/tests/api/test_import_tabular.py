"""The tabular import pipeline: idempotent apply, row rejection, and the API."""

import hashlib
import os
from collections.abc import AsyncIterator, Callable
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.integrations.storage import Storage, get_storage
from app.models.document import Document
from app.models.import_mapping import ImportMapping
from app.models.import_run import ImportRow, ImportRun, ImportStatus
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CatalogItem
from app.models.job import Job
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.purchase import PurchaseOrder, PurchaseOrderLine
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.services.import_tabular import run_import
from fastapi import FastAPI
from sqlalchemy import Select, func, select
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

_INVOICE_COLUMN_MAP = {
    "invoice_number": "Invoice Number",
    "issued_at": "Issued Date",
    "supplier_name": "Vendor",
    "description": "Description",
    "quantity": "Qty",
    "unit_price": "Rate",
    "currency": "Currency",
}


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Import tabular {label} {suffix}",
        auth_org_id=f"import-tabular-{label}-{suffix}",
        slug=f"import-tabular-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


async def _committed_tenants(engine: AsyncEngine, label: str) -> tuple[Tenant, Tenant]:
    """Commit tenants on an admin connection so the RLS probe can see them."""

    suffix = uuid4().hex[:8]
    first = Tenant.new(
        name=f"Import tabular {label} A {suffix}",
        auth_org_id=f"import-tabular-{label}-a-{suffix}",
        slug=f"import-tabular-{label}-a-{suffix}",
    )
    second = Tenant.new(
        name=f"Import tabular {label} B {suffix}",
        auth_org_id=f"import-tabular-{label}-b-{suffix}",
        slug=f"import-tabular-{label}-b-{suffix}",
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
        pytest.skip("DATABASE_URL_TEST is required for import tabular RLS tests")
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
        pytest.skip("DATABASE_URL_TEST is required for import tabular RLS tests")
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


async def _mapping(
    db: AsyncSession,
    tenant: Tenant,
    *,
    template: str,
    column_map: dict[str, str],
    tax_convention: str = "exclusive",
) -> ImportMapping:
    async with with_tenant(db, tenant.id):
        mapping = ImportMapping.new(
            tenant_id=tenant.id,
            name=f"{template} {uuid4().hex[:8]}",
            template=template,
            column_map=column_map,
            tax_convention=tax_convention,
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


async def _count(db: AsyncSession, statement: Select[tuple[int]]) -> int:
    return int(await db.scalar(statement) or 0)


async def _target_counts(db: AsyncSession, tenant_id: UUID) -> tuple[int, int, int, int, int]:
    return (
        await _count(
            db, select(func.count()).select_from(Supplier).where(Supplier.tenant_id == tenant_id)
        ),
        await _count(
            db,
            select(func.count()).select_from(CatalogItem).where(CatalogItem.tenant_id == tenant_id),
        ),
        await _count(
            db,
            select(func.count())
            .select_from(PurchaseOrder)
            .where(PurchaseOrder.tenant_id == tenant_id),
        ),
        await _count(
            db,
            select(func.count())
            .select_from(PurchaseOrderLine)
            .where(PurchaseOrderLine.tenant_id == tenant_id),
        ),
        await _count(
            db,
            select(func.count())
            .select_from(PriceObservation)
            .where(PriceObservation.tenant_id == tenant_id),
        ),
    )


async def _create_document_via_api(
    client: httpx.AsyncClient, headers: dict[str, str], storage: Storage, tenant_id: UUID
) -> str:
    data = (FIXTURES / "import_netsuite_po.csv").read_bytes()
    key = f"t/{tenant_id}/doc/{uuid4()}/import_netsuite_po.csv"
    storage.put_bytes(key, data, "text/csv")
    response = await client.post(
        "/documents",
        headers=headers,
        json={"storage_key": key, "filename": "import_netsuite_po.csv"},
    )
    assert response.status_code == 201
    return str(response.json()["id"])


async def _create_mapping_via_api(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    *,
    template: str,
    column_map: dict[str, str],
    tax_convention: str = "exclusive",
) -> str:
    response = await client.post(
        "/import-mappings",
        headers=headers,
        json={
            "name": f"api mapping {uuid4().hex[:8]}",
            "template": template,
            "column_map": column_map,
            "tax_convention": tax_convention,
        },
    )
    assert response.status_code == 201
    return str(response.json()["id"])


@pytest.mark.asyncio
async def test_po_import_creates_rows(db: AsyncSession, storage: Storage) -> None:
    tenant = await _tenant(db, "po-create")
    document = await _document(db, storage, tenant, "import_netsuite_po.csv")
    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    run = await _run(db, tenant, document, mapping)

    async with with_tenant(db, tenant.id):
        summary = await run_import(db, run.id)

        assert summary.rows_total == 12
        assert summary.inserted == 12
        assert summary.rejected == 0

        supplier_count, catalog_item_count = (
            await _count(
                db,
                select(func.count()).select_from(Supplier).where(Supplier.tenant_id == tenant.id),
            ),
            await _count(
                db,
                select(func.count())
                .select_from(CatalogItem)
                .where(CatalogItem.tenant_id == tenant.id),
            ),
        )
        assert supplier_count == 12
        assert catalog_item_count == 12

        observations = list(
            (
                await db.scalars(
                    select(PriceObservation).where(PriceObservation.tenant_id == tenant.id)
                )
            ).all()
        )
        assert len(observations) == 12
        assert all(obs.source_type == SourceType.CSV.value for obs in observations)
        assert all(
            obs.normalization_status == NormalizationStatus.PENDING.value for obs in observations
        )
        assert all(obs.canonical_item_id is None for obs in observations)


@pytest.mark.asyncio
async def test_reimport_is_noop(db: AsyncSession, storage: Storage) -> None:
    tenant = await _tenant(db, "reimport")
    document = await _document(db, storage, tenant, "import_netsuite_po.csv")
    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)

    first_run = await _run(db, tenant, document, mapping)
    async with with_tenant(db, tenant.id):
        await run_import(db, first_run.id)
        counts_after_first = await _target_counts(db, tenant.id)

    second_run = await _run(db, tenant, document, mapping)
    async with with_tenant(db, tenant.id):
        summary = await run_import(db, second_run.id)
        counts_after_second = await _target_counts(db, tenant.id)

    assert summary.skipped == 12
    assert summary.inserted == 0
    assert summary.updated == 0
    assert counts_after_second == counts_after_first


@pytest.mark.asyncio
async def test_partial_failure_isolates_rows(db: AsyncSession, storage: Storage) -> None:
    tenant = await _tenant(db, "partial")
    document = await _document(db, storage, tenant, "import_netsuite_po_partial.csv")
    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    run = await _run(db, tenant, document, mapping)

    async with with_tenant(db, tenant.id):
        summary = await run_import(db, run.id)

        assert summary.rows_total == 12
        assert summary.inserted == 11
        assert summary.rejected == 1

        rejected_rows = list(
            (
                await db.scalars(
                    select(ImportRow).where(
                        ImportRow.import_run_id == run.id, ImportRow.outcome == "rejected"
                    )
                )
            ).all()
        )
        assert len(rejected_rows) == 1
        assert rejected_rows[0].reason == "unit_price not numeric"


@pytest.mark.asyncio
async def test_inclusive_convention_sets_flag(db: AsyncSession, storage: Storage) -> None:
    tenant = await _tenant(db, "inclusive")
    document = await _document(db, storage, tenant, "import_netsuite_po_inclusive.csv")
    column_map = {**_PO_COLUMN_MAP, "tax_rate": "Tax Rate"}
    mapping = await _mapping(
        db, tenant, template="po", column_map=column_map, tax_convention="inclusive"
    )
    run = await _run(db, tenant, document, mapping)

    async with with_tenant(db, tenant.id):
        summary = await run_import(db, run.id)
        observations = list(
            (
                await db.scalars(
                    select(PriceObservation).where(PriceObservation.tenant_id == tenant.id)
                )
            ).all()
        )

    assert summary.inserted == 3
    assert observations
    for observation in observations:
        assert observation.tax_included is True
        assert observation.tax_rate == Decimal("0.20")


@pytest.mark.asyncio
async def test_invoice_template_upserts_header(db: AsyncSession, storage: Storage) -> None:
    tenant = await _tenant(db, "invoice-header")
    document = await _document(db, storage, tenant, "import_netsuite_invoice_two_lines.csv")
    mapping = await _mapping(db, tenant, template="invoice", column_map=_INVOICE_COLUMN_MAP)
    run = await _run(db, tenant, document, mapping)

    async with with_tenant(db, tenant.id):
        summary = await run_import(db, run.id)

        invoices = list(
            (await db.scalars(select(Invoice).where(Invoice.tenant_id == tenant.id))).all()
        )
        assert len(invoices) == 1
        lines = list(
            (
                await db.scalars(
                    select(InvoiceLine).where(InvoiceLine.invoice_id == invoices[0].id)
                )
            ).all()
        )
        assert len(lines) == 2

        rows = list(
            (
                await db.scalars(
                    select(ImportRow)
                    .where(ImportRow.import_run_id == run.id)
                    .order_by(ImportRow.row_index)
                )
            ).all()
        )

    assert summary.inserted == 1
    assert summary.updated == 1
    assert [row.outcome for row in rows] == ["inserted", "updated"]


@pytest.mark.asyncio
async def test_start_import_202_and_enqueues(
    client: httpx.AsyncClient,
    db: AsyncSession,
    storage: Storage,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "start")
    document = await _document(db, storage, tenant, "import_netsuite_po.csv")
    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)

    response = await client.post(
        "/imports",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"document_id": str(document.id), "mapping_id": str(mapping.id)},
    )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == ImportStatus.QUEUED.value

    key = f"import:{document.id}:{mapping.id}"
    job = await db.scalar(select(Job).where(Job.idempotency_key == key))
    assert job is not None
    assert job.name == "import_tabular"


@pytest.mark.asyncio
async def test_start_twice_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    storage: Storage,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "twice")
    document = await _document(db, storage, tenant, "import_netsuite_po.csv")
    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    body = {"document_id": str(document.id), "mapping_id": str(mapping.id)}

    first = await client.post("/imports", headers=headers, json=body)
    second = await client.post("/imports", headers=headers, json=body)

    assert first.status_code == 202
    assert second.status_code == 409
    assert second.json()["type"] == "import_already_running"


@pytest.mark.asyncio
async def test_start_with_invalid_mapping_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    storage: Storage,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "invalid-mapping")
    document = await _document(db, storage, tenant, "import_netsuite_po.csv")
    bad_column_map = {**_PO_COLUMN_MAP, "unit_price": "Does Not Exist"}
    mapping = await _mapping(db, tenant, template="po", column_map=bad_column_map)

    response = await client.post(
        "/imports",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"document_id": str(document.id), "mapping_id": str(mapping.id)},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "mapping_invalid"


@pytest.mark.asyncio
async def test_start_cross_tenant_document_404(  # noqa: PLR0913, PLR0917 -- RLS fixture wiring
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    db: AsyncSession,
    storage: Storage,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    del db
    tenant_a, tenant_b = await _committed_tenants(engine, "cross")
    headers_a = auth_headers(tenant_a.id, "buyer", org_id=tenant_a.auth_org_id)
    admin_headers_b = auth_headers(tenant_b.id, "admin", org_id=tenant_b.auth_org_id)
    headers_b = auth_headers(tenant_b.id, "buyer", org_id=tenant_b.auth_org_id)

    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = app.dependency_overrides[get_session]
        app.dependency_overrides[get_session] = lambda: probe
        try:
            document_id = await _create_document_via_api(client, headers_a, storage, tenant_a.id)
            mapping_id = await _create_mapping_via_api(
                client, admin_headers_b, template="po", column_map=_PO_COLUMN_MAP
            )
            response = await client.post(
                "/imports",
                headers=headers_b,
                json={"document_id": document_id, "mapping_id": mapping_id},
            )
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_unparseable_file_marks_failed(db: AsyncSession, storage: Storage) -> None:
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
            sha256=hashlib.sha256(garbage).hexdigest(),
        )
        db.add(document)
        await db.flush()

    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    run = await _run(db, tenant, document, mapping)

    async with with_tenant(db, tenant.id):
        await run_import(db, run.id)
        await db.refresh(run)

    assert run.status == ImportStatus.FAILED.value
    assert run.error is not None
