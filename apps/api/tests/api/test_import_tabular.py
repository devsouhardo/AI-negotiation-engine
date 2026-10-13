"""The tabular import pipeline: idempotent apply, row rejection, and the API."""

import hashlib
import os
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import current_tenant_id, with_tenant
from app.integrations.storage import Storage, get_storage
from app.jobs import import_tabular as _import_job  # noqa: F401 -- registers its handler
from app.jobs.normalize import normalize_observations
from app.jobs.queue import IMPORT_TABULAR_PRIORITY
from app.jobs.realize_savings import realize_savings as realize_savings_job
from app.jobs.worker import Worker
from app.models.document import Document
from app.models.import_mapping import ImportMapping
from app.models.import_run import ImportRow, ImportRun, ImportStatus
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem, CatalogItem
from app.models.job import Job
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.purchase import PurchaseOrder, PurchaseOrderLine
from app.models.savings import SavingsEvent, SavingsStage
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.services import import_tabular
from app.services.import_tabular import RowRejectedError, run_import
from fastapi import FastAPI
from sqlalchemy import Select, event, func, select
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
    return await _document_data(db, storage, tenant, fixture_name, data)


async def _document_data(
    db: AsyncSession, storage: Storage, tenant: Tenant, filename: str, data: bytes
) -> Document:
    key = f"t/{tenant.id}/doc/{uuid4()}/{filename}"
    storage.put_bytes(key, data, "text/csv")
    async with with_tenant(db, tenant.id):
        document = Document.new(
            tenant_id=tenant.id,
            storage_key=key,
            filename=filename,
            mime="text/csv",
            size=len(data),
            sha256=hashlib.sha256(data + tenant.id.bytes).hexdigest(),
        )
        db.add(document)
        await db.flush()
    return document


async def _mapped_catalog_item(  # noqa: PLR0913 -- test fixture inputs
    db: AsyncSession,
    tenant: Tenant,
    *,
    supplier_name: str,
    supplier_sku: str,
    description: str,
    item_name: str = "Nitrile gloves",
) -> tuple[Supplier, CanonicalItem, CatalogItem]:
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id,
            name=supplier_name,
            normalized_name=supplier_name.lower(),
        )
        item = CanonicalItem.new(tenant_id=tenant.id, name=item_name, base_unit="each")
        catalog_item = CatalogItem.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            supplier_sku=supplier_sku,
            description=description,
            canonical_item_id=item.id,
        )
        db.add_all([supplier, item, catalog_item])
        await db.flush()
    return supplier, item, catalog_item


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


@pytest.mark.gate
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
        assert all(obs.source_type == SourceType.PO.value for obs in observations)
        assert all(
            obs.normalization_status == NormalizationStatus.PENDING.value for obs in observations
        )
        assert all(obs.canonical_item_id is None for obs in observations)


@pytest.mark.asyncio
async def test_import_links_catalog_mapping_and_template_source_type(
    db: AsyncSession, storage: Storage
) -> None:
    tenant = await _tenant(db, "mapped-source")
    description = "Nitrile gloves box of 100"
    _po_supplier, item, _po_catalog = await _mapped_catalog_item(
        db,
        tenant,
        supplier_name="Northwind Traders",
        supplier_sku="SKU-1",
        description=description,
    )
    _invoice_supplier, invoice_item, _invoice_catalog = await _mapped_catalog_item(
        db,
        tenant,
        supplier_name="Acme Distribution",
        supplier_sku="ACME-1",
        description=description,
        item_name="Nitrile gloves invoice",
    )
    po_document = await _document(db, storage, tenant, "import_netsuite_po.csv")
    invoice_document = await _document(db, storage, tenant, "import_netsuite_invoice_two_lines.csv")
    po_mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    invoice_mapping = await _mapping(db, tenant, template="invoice", column_map=_INVOICE_COLUMN_MAP)
    po_run = await _run(db, tenant, po_document, po_mapping)
    invoice_run = await _run(db, tenant, invoice_document, invoice_mapping)

    async with with_tenant(db, tenant.id):
        po_summary = await run_import(db, po_run.id)
        invoice_summary = await run_import(db, invoice_run.id)
        observations = (
            await db.scalars(
                select(PriceObservation).where(
                    PriceObservation.tenant_id == tenant.id,
                    PriceObservation.canonical_item_id.in_((item.id, invoice_item.id)),
                )
            )
        ).all()

    assert po_summary.inserted == 12
    assert invoice_summary.inserted == 1
    assert {observation.source_type for observation in observations} == {
        SourceType.PO.value,
        SourceType.INVOICE.value,
    }
    po_observation = next(
        observation
        for observation in observations
        if observation.source_type == SourceType.PO.value
    )
    invoice_observation = next(
        observation
        for observation in observations
        if observation.source_type == SourceType.INVOICE.value
    )
    assert po_observation.canonical_item_id == item.id
    assert invoice_observation.canonical_item_id == invoice_item.id


@pytest.mark.gate
@pytest.mark.asyncio
async def test_imported_mapped_observation_is_normalized(
    db: AsyncSession, storage: Storage
) -> None:
    tenant = await _tenant(db, "mapped-normalize")
    _, item, _ = await _mapped_catalog_item(
        db,
        tenant,
        supplier_name="Northwind Traders",
        supplier_sku="SKU-1",
        description="Nitrile gloves box of 100",
    )
    async with with_tenant(db, tenant.id):
        db.add(TenantSettings.new(tenant.id))
        await db.flush()
    document = await _document(db, storage, tenant, "import_netsuite_po.csv")
    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    run = await _run(db, tenant, document, mapping)

    async with with_tenant(db, tenant.id):
        await run_import(db, run.id)
        observation = await db.scalar(
            select(PriceObservation).where(
                PriceObservation.tenant_id == tenant.id,
                PriceObservation.canonical_item_id == item.id,
            )
        )
        assert observation is not None
        await normalize_observations(db, {"observation_ids": [str(observation.id)]})
        await db.refresh(observation)

    assert observation.normalization_status == NormalizationStatus.NORMALIZED.value
    assert observation.normalized_unit_price == Decimal("48.000000")
    assert observation.confidence == "verified"


@pytest.mark.gate
@pytest.mark.asyncio
async def test_import_normalize_realize_chain(db: AsyncSession, storage: Storage) -> None:
    tenant = await _tenant(db, "mapped-realize")
    supplier, item, _ = await _mapped_catalog_item(
        db,
        tenant,
        supplier_name="Northwind Traders",
        supplier_sku="SKU-1",
        description="Nitrile gloves box of 100",
    )
    async with with_tenant(db, tenant.id):
        db.add(TenantSettings.new(tenant.id))
        await db.flush()

    po_data = (
        b"PO Number,Order Date,Vendor,Vendor SKU,Description,Qty,Rate,Currency\n"
        b"PO-BASELINE,2026-08-01,Northwind Traders,SKU-1,Nitrile gloves box of 100,10,48.00,USD\n"
    )
    invoice_data = (
        b"Invoice Number,Issued Date,Vendor,Description,Qty,Rate,Currency\n"
        b"INV-LATER,2026-09-15,Northwind Traders,Nitrile gloves box of 100,10,45.00,USD\n"
    )
    po_document = await _document_data(db, storage, tenant, "baseline.csv", po_data)
    invoice_document = await _document_data(db, storage, tenant, "later-invoice.csv", invoice_data)
    po_mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    invoice_mapping = await _mapping(db, tenant, template="invoice", column_map=_INVOICE_COLUMN_MAP)
    po_run = await _run(db, tenant, po_document, po_mapping)
    invoice_run = await _run(db, tenant, invoice_document, invoice_mapping)

    async with with_tenant(db, tenant.id):
        await run_import(db, po_run.id)
        baseline = await db.scalar(
            select(PriceObservation).where(
                PriceObservation.tenant_id == tenant.id,
                PriceObservation.source_type == SourceType.PO.value,
            )
        )
        assert baseline is not None
        await normalize_observations(db, {"observation_ids": [str(baseline.id)]})
        await db.refresh(baseline)
        assert baseline.normalization_status == NormalizationStatus.NORMALIZED.value

        event = SavingsEvent.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            baseline_price=Decimal("48.00"),
            baseline_source=SourceType.PO.value,
            baseline_observation_id=baseline.id,
            baseline_date=baseline.observed_at.date(),
            quantity=Decimal("10"),
            currency="USD",
            agreed_price=Decimal("45.00"),
            agreed_savings=Decimal("30.00"),
            agreed_at=datetime(2026, 8, 2, tzinfo=UTC),
            status=SavingsStage.AGREED,
        )
        db.add(event)
        await db.flush()

        await run_import(db, invoice_run.id)
        invoice_observation = await db.scalar(
            select(PriceObservation).where(
                PriceObservation.tenant_id == tenant.id,
                PriceObservation.source_type == SourceType.INVOICE.value,
            )
        )
        assert invoice_observation is not None
        assert invoice_observation.canonical_item_id == item.id
        await normalize_observations(db, {"observation_ids": [str(invoice_observation.id)]})
        await db.refresh(invoice_observation)
        assert invoice_observation.normalization_status == NormalizationStatus.NORMALIZED.value

        await realize_savings_job(db, {"observation_ids": [str(invoice_observation.id)]})
        await db.refresh(event)

    assert event.status == SavingsStage.REALIZED.value
    assert event.realized_price == Decimal("45.000000")
    assert event.realized_savings == Decimal("30.00")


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
async def test_invoice_row_observation_source_id_resolves_via_invoice_line(
    db: AsyncSession, storage: Storage
) -> None:
    tenant = await _tenant(db, "inv-source-id")
    document = await _document(db, storage, tenant, "import_netsuite_invoice_two_lines.csv")
    mapping = await _mapping(db, tenant, template="invoice", column_map=_INVOICE_COLUMN_MAP)
    run = await _run(db, tenant, document, mapping)

    async with with_tenant(db, tenant.id):
        await run_import(db, run.id)

        line_ids = set(
            (
                await db.scalars(select(InvoiceLine.id).where(InvoiceLine.tenant_id == tenant.id))
            ).all()
        )
        observation_source_ids = list(
            (
                await db.scalars(
                    select(PriceObservation.source_id).where(
                        PriceObservation.tenant_id == tenant.id,
                        PriceObservation.source_type == "invoice",
                    )
                )
            ).all()
        )

    assert observation_source_ids
    assert set(observation_source_ids) <= line_ids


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

    key = f"import:{body['id']}"
    job = await db.scalar(select(Job).where(Job.idempotency_key == key))
    assert job is not None
    assert job.name == "import_tabular"
    assert job.priority == IMPORT_TABULAR_PRIORITY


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
async def test_reimport_after_a_finished_run_gets_its_own_job(
    client: httpx.AsyncClient,
    db: AsyncSession,
    storage: Storage,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Re-importing the same file with the same mapping runs (as a no-op), never sits queued."""

    tenant = await _tenant(db, "reimport")
    document = await _document(db, storage, tenant, "import_netsuite_po.csv")
    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    body = {"document_id": str(document.id), "mapping_id": str(mapping.id)}

    first = await client.post("/imports", headers=headers, json=body)
    async with with_tenant(db, tenant.id):
        run = await db.get(ImportRun, UUID(first.json()["id"]))
        assert run is not None
        run.status = ImportStatus.DONE.value
        await db.flush()
    second = await client.post("/imports", headers=headers, json=body)

    assert second.status_code == 202
    job = await db.scalar(select(Job).where(Job.idempotency_key == f"import:{second.json()['id']}"))
    assert job is not None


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


@pytest.mark.asyncio
async def test_unparseable_file_reports_failed_with_its_reason(
    client: httpx.AsyncClient,
    db: AsyncSession,
    storage: Storage,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """#782: the job finishes (done) but the run failed, and the report says failed, not done."""

    tenant = await _tenant(db, "bad-file")
    garbage = bytes([0x81, 0x8D, 0x90, 0x9D]) * 20
    document = await _document_data(db, storage, tenant, "garbage.csv", garbage)
    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    started = await client.post(
        "/imports",
        headers=headers,
        json={"document_id": str(document.id), "mapping_id": str(mapping.id)},
    )
    assert started.status_code == 202
    run_id = started.json()["id"]
    async with with_tenant(db, tenant.id):
        job = await db.scalar(select(Job).where(Job.idempotency_key == f"import:{run_id}"))
    assert job is not None
    await Worker().process_job(db, job)
    assert job.status == "done"

    report = await client.get(f"/imports/{run_id}", headers=headers)
    runs = await client.get(f"/imports?document_id={document.id}", headers=headers)

    assert report.status_code == 200
    assert report.json()["status"] == ImportStatus.FAILED.value
    assert runs.json()[0]["status"] == ImportStatus.FAILED.value
    assert runs.json()[0]["error"] == "undecodable bytes"


async def _committed_counts(
    engine: AsyncEngine, tenant_id: UUID, run_id: UUID
) -> tuple[str, int, int]:
    """Read a run's status, total and processed rows on another connection: only what committed."""

    token = current_tenant_id.set(None)
    try:
        async with (
            AsyncSession(bind=engine, expire_on_commit=False) as observer,
            with_tenant(observer, tenant_id),
        ):
            run = await observer.get(ImportRun, run_id)
            assert run is not None
            processed = run.inserted + run.updated + run.skipped + run.rejected
            return run.status, run.rows_total, processed
    finally:
        current_tenant_id.reset(token)


@pytest.mark.asyncio
async def test_running_import_commits_its_total_and_counts_as_it_goes(
    engine: AsyncEngine, storage: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#781: GET /imports/{id} reads "8 of 12 rows" while the run's own rows are uncommitted."""

    tenant, _ = await _committed_tenants(engine, "progress")
    data = (FIXTURES / "import_netsuite_po_three_bad.csv").read_bytes()
    key = f"t/{tenant.id}/doc/{uuid4()}/progress.csv"
    storage.put_bytes(key, data, "text/csv")
    async with (
        AsyncSession(bind=engine, expire_on_commit=False) as admin,
        with_tenant(admin, tenant.id),
    ):
        document = Document.new(
            tenant_id=tenant.id,
            storage_key=key,
            filename="progress.csv",
            mime="text/csv",
            size=len(data),
            sha256=hashlib.sha256(data + tenant.id.bytes).hexdigest(),
        )
        mapping = ImportMapping.new(
            tenant_id=tenant.id,
            name=f"progress {uuid4().hex[:8]}",
            template="po",
            column_map=_PO_COLUMN_MAP,
            tax_convention="exclusive",
        )
        admin.add_all((document, mapping))
        await admin.flush()
        run = ImportRun.new(tenant_id=tenant.id, document_id=document.id, mapping_id=mapping.id)
        admin.add(run)

    observed: list[tuple[str, int, int]] = []
    process_row = import_tabular._process_row

    async def observing_process_row(*args: object) -> None:
        if args[5] in {1, 9}:  # row_index: before the first row, and after the second checkpoint
            observed.append(await _committed_counts(engine, tenant.id, run.id))
        await process_row(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(import_tabular, "_PROGRESS_INTERVAL", 4)
    monkeypatch.setattr(import_tabular, "_process_row", observing_process_row)

    async def no_follow_up_jobs(*_args: object) -> None:
        """Committed renormalize and matching jobs would outlive this test's tenant."""

    monkeypatch.setattr(import_tabular, "_enqueue_matching", no_follow_up_jobs)
    monkeypatch.setattr("app.services.normalization.enqueue_renormalize", no_follow_up_jobs)

    async with (
        AsyncSession(bind=engine, expire_on_commit=False) as worker,
        with_tenant(worker, tenant.id),
    ):
        summary = await run_import(worker, run.id)

    assert observed == [("running", 12, 0), ("running", 12, 8)]
    assert summary.rows_total == 12
    assert await _committed_counts(engine, tenant.id, run.id) == ("done", 12, 12)


def _po_csv(rows: list[tuple[str, str, str, str]]) -> bytes:
    header = "PO Number,Order Date,Vendor,Vendor SKU,Description,Qty,Rate,Currency\n"
    body = "".join(
        f"{po},2026-08-01,{vendor},,{description},2,{rate},USD\n"
        for po, vendor, description, rate in rows
    )
    return (header + body).encode()


@pytest.mark.asyncio
async def test_po_import_caches_lookups_per_run(db: AsyncSession, storage: Storage) -> None:
    """Repeating suppliers, items and POs cost no extra round trips per row (#558)."""

    tenant = await _tenant(db, "round-trips")
    rows = [
        (f"PO-{index // 10}", f"Vendor {index % 2}", f"Item {index % 5}", "4.50")
        for index in range(60)
    ]
    document = await _document_data(db, storage, tenant, "round_trips.csv", _po_csv(rows))
    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    run = await _run(db, tenant, document, mapping)

    statements: list[str] = []

    def _count_statement(*args: object) -> None:
        statements.append(str(args[2]))

    sync_engine = cast("AsyncEngine", db.bind).sync_engine
    event.listen(sync_engine, "before_cursor_execute", _count_statement)
    try:
        async with with_tenant(db, tenant.id):
            summary = await run_import(db, run.id)
    finally:
        event.remove(sync_engine, "before_cursor_execute", _count_statement)

    assert summary.inserted + summary.updated == 60
    # Per row: savepoint, row-hash check, three inserts, release. The old path
    # also looked up the site, supplier, catalog item, PO and max(line_no).
    assert len(statements) < 60 * 7, len(statements)

    async with with_tenant(db, tenant.id):
        line_numbers = list(
            (
                await db.scalars(
                    select(PurchaseOrderLine.line_no)
                    .join(PurchaseOrder)
                    .where(PurchaseOrder.tenant_id == tenant.id, PurchaseOrder.po_number == "PO-0")
                    .order_by(PurchaseOrderLine.line_no)
                )
            ).all()
        )
    assert line_numbers == list(range(1, 11))


@pytest.mark.asyncio
async def test_rejected_row_does_not_poison_run_cache(
    db: AsyncSession, storage: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row rolled back after creating a supplier, item and PO leaves no stale cache."""

    tenant = await _tenant(db, "cache-rollback")
    rows = [("PO-9", "Fresh Co", "Gloves", "13"), ("PO-9", "Fresh Co", "Gloves", "4.50")]
    document = await _document_data(db, storage, tenant, "cache_rollback.csv", _po_csv(rows))
    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    run = await _run(db, tenant, document, mapping)

    real_new = PriceObservation.new

    class _RejectingObservation:
        @staticmethod
        def new(**kwargs: object) -> PriceObservation:
            if kwargs["quoted_price"] == Decimal(13):
                raise RowRejectedError("unit_price not numeric")
            return real_new(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(import_tabular, "PriceObservation", _RejectingObservation)

    async with with_tenant(db, tenant.id):
        summary = await run_import(db, run.id)

        assert summary.rejected == 1
        assert summary.inserted == 1
        lines = list(
            (
                await db.scalars(
                    select(PurchaseOrderLine).where(PurchaseOrderLine.tenant_id == tenant.id)
                )
            ).all()
        )
        assert [line.line_no for line in lines] == [1]
        assert await _target_counts(db, tenant.id) == (1, 1, 1, 1, 1)


@pytest.mark.gate
@pytest.mark.asyncio
async def test_import_enqueues_matching_for_new_catalog_items(
    db: AsyncSession, storage: Storage
) -> None:
    """#672: an import leaves no catalog item without a matching job."""

    tenant = await _tenant(db, "match-enqueue")
    document = await _document(db, storage, tenant, "import_netsuite_po.csv")
    mapping = await _mapping(db, tenant, template="po", column_map=_PO_COLUMN_MAP)
    run = await _run(db, tenant, document, mapping)

    async with with_tenant(db, tenant.id):
        await run_import(db, run.id)
        catalog_ids = {
            str(item_id)
            for item_id in (
                await db.scalars(
                    select(CatalogItem.id).where(
                        CatalogItem.tenant_id == tenant.id,
                        CatalogItem.canonical_item_id.is_(None),
                    )
                )
            ).all()
        }
        jobs = list(
            (
                await db.scalars(
                    select(Job).where(Job.tenant_id == tenant.id, Job.name == "match_catalog_items")
                )
            ).all()
        )

    assert len(catalog_ids) == 12
    assert len(jobs) == 1
    assert set(cast("list[str]", jobs[0].payload["catalog_item_ids"])) == catalog_ids


COVERS = [
    "POST /documents",
    "POST /import-mappings",
    "POST /imports",
]
