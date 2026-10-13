"""Apply a saved mapping and a tabular document into ledger rows, idempotently.

One row becomes at most one ``import_row`` with a non-``rejected`` outcome,
ever, for a given mapping: the partial unique index on
``(tenant_id, mapping_id, row_hash)`` is what makes a re-import a no-op. A
rejected row can recur on every re-import (helpful for reporting), which is
why ``rejected`` outcomes are excluded from that index.

The rows land in the caller's transaction and commit together. The run's
status, total and counts also commit on their own connection as the import
advances (``_publish_progress``), so ``GET /imports/{id}`` shows "640 of 1,204
rows" while the rows themselves are still uncommitted.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import cast
from uuid import UUID

from sqlalchemy import Select, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.db.base import uuid7
from app.db.tenant import current_tenant_id, with_tenant
from app.integrations.storage import Storage, get_storage
from app.integrations.tabular import Cell, Parsed, Row, TabularParseError
from app.integrations.tabular import parse as parse_tabular
from app.logging import get_logger
from app.models.document import Document
from app.models.import_mapping import ImportMapping, TaxConvention, Template
from app.models.import_run import ImportRow, ImportRowOutcome, ImportRun, ImportStatus
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CatalogItem
from app.models.price_observation import PriceObservation, SourceType
from app.models.purchase import PurchaseOrder, PurchaseOrderLine
from app.models.site import Site
from app.models.supplier import Supplier
from app.rules.currency import ISO_4217
from app.services.audit import audit
from app.services.purchase_orders import po_hash
from app.services.sites import default_site

_PROGRESS_INTERVAL = 100
_DEFAULT_UNIT = "each"

REASON_MISSING_SUPPLIER = "missing supplier_name"
REASON_UNIT_PRICE_NOT_NUMERIC = "unit_price not numeric"
REASON_QUANTITY_NOT_POSITIVE = "quantity not positive"
REASON_DATE_UNPARSEABLE = "date unparseable"
REASON_TAX_INCLUDED_UNRECOGNIZED = "tax_included value not recognized"
REASON_CURRENCY_NOT_ISO4217 = "currency not ISO 4217"
REASON_OVERFLOW_CELLS = "row has overflow cells"

_LEGAL_SUFFIXES = frozenset({"ltd", "inc", "llc", "co", "gmbh"})
_PUNCTUATION = re.compile(r"[^\w\s]")

_TRUE_TAX_TOKENS = frozenset({"y", "yes", "true", "1", "inc"})
_FALSE_TAX_TOKENS = frozenset({"n", "no", "false", "0", "ex"})


class RowRejectedError(Exception):
    """One row failed a deterministic check; its reason is one of the seven."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ImportSummary:
    """Final counters for one completed (or failed) import run."""

    rows_total: int
    inserted: int
    updated: int
    skipped: int
    rejected: int


class RunCache:
    """Per-run lookups that repeat across rows, undone when a row rolls back.

    Keys are tuples such as ``("supplier", normalized_name)``; values are ids or
    the next line number. Every write is journaled so ``undo`` can forget what a
    rolled-back savepoint created, and ``commit`` keeps it once the row lands.
    """

    def __init__(self) -> None:
        self._values: dict[tuple[object, ...], object] = {}
        self._journal: list[tuple[tuple[object, ...], object]] = []

    def get(self, key: tuple[object, ...]) -> object:
        return self._values.get(key, _MISSING)

    def set(self, key: tuple[object, ...], value: object) -> None:
        self._journal.append((key, self._values.get(key, _MISSING)))
        self._values[key] = value

    def commit(self) -> None:
        self._journal.clear()

    def undo(self) -> None:
        while self._journal:
            key, previous = self._journal.pop()
            if previous is _MISSING:
                self._values.pop(key, None)
            else:
                self._values[key] = previous


_MISSING = object()


@dataclass(frozen=True)
class NormalizedRow:
    """A PO or invoice goods line, validated and ready to apply."""

    supplier_name: str
    supplier_sku: str | None
    description: str
    quantity: Decimal
    unit_price: Decimal
    currency: str
    tax_included: bool | None
    tax_rate: Decimal | None
    site_id: UUID
    header_number: str
    header_date: date
    paid_at: date | None


def _encode_cell(value: Cell) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def row_hash(template: str, mapped_values: Mapping[str, Cell]) -> str:
    """Hash a row's mapped target values, independent of unmapped columns.

    ``Decimal`` values keep their exact scale (``48.00`` and ``48.0`` hash
    differently) and ``date`` values use ISO form; ``json.dumps(sort_keys=True)``
    orders the targets so key order in ``mapped_values`` never matters.
    """

    payload = {
        "template": template,
        "values": {key: _encode_cell(value) for key, value in mapped_values.items()},
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def normalize_name(name: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace, and drop a legal suffix."""

    lowered = _PUNCTUATION.sub("", name.strip().lower())
    words = lowered.split()
    while words and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def parse_tax_included(value: Cell) -> bool:
    """Parse a per-row ``tax_included`` cell, or reject an unrecognized value."""

    if isinstance(value, str):
        token = value.strip().lower()
        if token in _TRUE_TAX_TOKENS:
            return True
        if token in _FALSE_TAX_TOKENS:
            return False
    elif isinstance(value, Decimal):
        if value == 1:
            return True
        if value == 0:
            return False
    raise RowRejectedError(REASON_TAX_INCLUDED_UNRECOGNIZED)


def _cell_to_str(value: Cell | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    if isinstance(value, Decimal):
        return str(value)
    return value.isoformat()


def _extract_mapped(column_map: Mapping[str, str], raw_row: Row) -> dict[str, Cell]:
    return {target: cast("Cell", raw_row.get(source)) for target, source in column_map.items()}


def _resolve_tax(
    tax_convention: TaxConvention, mapped: Mapping[str, Cell]
) -> tuple[bool | None, Decimal | None]:
    rate_cell = mapped.get("tax_rate")
    rate = rate_cell if isinstance(rate_cell, Decimal) else None
    if tax_convention == TaxConvention.EXCLUSIVE:
        return False, rate
    if tax_convention == TaxConvention.INCLUSIVE:
        return True, rate
    return parse_tax_included(mapped.get("tax_included")), rate


async def _resolve_site_id(
    session: AsyncSession,
    tenant_id: UUID,
    mapping: ImportMapping,
    mapped: Mapping[str, Cell],
    cache: RunCache,
) -> UUID:
    site_name = _cell_to_str(mapped.get("site"))
    if site_name is not None:
        lowered_name = site_name.lower()
        site_id = cache.get(("site", lowered_name))
        if site_id is _MISSING:
            site_id = await session.scalar(
                select(Site.id).where(
                    Site.tenant_id == tenant_id, func.lower(Site.name) == lowered_name
                )
            )
            cache.set(("site", lowered_name), site_id)
        if site_id is not None:
            return cast("UUID", site_id)
    if mapping.site_default is not None:
        return mapping.site_default
    default_id = cache.get(("default_site",))
    if default_id is _MISSING:
        default_id = (await default_site(session, tenant_id)).id
        cache.set(("default_site",), default_id)
    return cast("UUID", default_id)


async def _normalize_goods_row(  # noqa: PLR0913, PLR0917 -- one keyword per validation input
    session: AsyncSession,
    tenant_id: UUID,
    template: Template,
    tax_convention: TaxConvention,
    mapping: ImportMapping,
    mapped: Mapping[str, Cell],
    cache: RunCache,
) -> NormalizedRow:
    """Validate and coerce one PO or invoice row, or raise ``RowRejectedError``."""

    supplier_name = _cell_to_str(mapped.get("supplier_name"))
    if supplier_name is None:
        raise RowRejectedError(REASON_MISSING_SUPPLIER)

    quantity = mapped.get("quantity")
    if not isinstance(quantity, Decimal) or quantity <= 0:
        raise RowRejectedError(REASON_QUANTITY_NOT_POSITIVE)

    unit_price = mapped.get("unit_price")
    if not isinstance(unit_price, Decimal):
        raise RowRejectedError(REASON_UNIT_PRICE_NOT_NUMERIC)

    header_key = "po_number" if template == Template.PO else "invoice_number"
    header_number = _cell_to_str(mapped.get(header_key)) or ""

    date_key = "ordered_at" if template == Template.PO else "issued_at"
    header_date = mapped.get(date_key)
    if not isinstance(header_date, date):
        raise RowRejectedError(REASON_DATE_UNPARSEABLE)

    currency_text = _cell_to_str(mapped.get("currency"))
    currency = (currency_text or mapping.currency_default or "").upper()
    if currency not in ISO_4217:
        raise RowRejectedError(REASON_CURRENCY_NOT_ISO4217)

    tax_included, tax_rate = _resolve_tax(tax_convention, mapped)
    site_id = await _resolve_site_id(session, tenant_id, mapping, mapped, cache)

    paid_at_cell = mapped.get("paid_at") if template == Template.INVOICE else None
    paid_at = paid_at_cell if isinstance(paid_at_cell, date) else None

    return NormalizedRow(
        supplier_name=supplier_name,
        supplier_sku=_cell_to_str(mapped.get("supplier_sku")),
        description=_cell_to_str(mapped.get("description")) or "",
        quantity=quantity,
        unit_price=unit_price,
        currency=currency,
        tax_included=tax_included,
        tax_rate=tax_rate,
        site_id=site_id,
        header_number=header_number,
        header_date=header_date,
        paid_at=paid_at,
    )


async def _get_or_create_supplier(
    session: AsyncSession, tenant_id: UUID, name: str, cache: RunCache
) -> UUID:
    normalized = normalize_name(name)
    cached = cache.get(("supplier", normalized))
    if cached is not _MISSING:
        return cast("UUID", cached)
    supplier_id = await session.scalar(
        select(Supplier.id).where(
            Supplier.tenant_id == tenant_id, Supplier.normalized_name == normalized
        )
    )
    if supplier_id is None:
        supplier = Supplier.new(tenant_id=tenant_id, name=name.strip(), normalized_name=normalized)
        session.add(supplier)
        supplier_id = supplier.id
    cache.set(("supplier", normalized), supplier_id)
    return supplier_id


async def _find_catalog_item(
    session: AsyncSession,
    tenant_id: UUID,
    supplier_id: UUID,
    supplier_sku: str | None,
    description: str,
) -> CatalogItem | None:
    statement: Select[tuple[CatalogItem]]
    if supplier_sku is not None:
        statement = select(CatalogItem).where(
            CatalogItem.tenant_id == tenant_id,
            CatalogItem.supplier_id == supplier_id,
            CatalogItem.supplier_sku == supplier_sku,
        )
    else:
        statement = select(CatalogItem).where(
            CatalogItem.tenant_id == tenant_id,
            CatalogItem.supplier_id == supplier_id,
            func.lower(CatalogItem.description) == description.strip().lower(),
        )
        # An import without a SKU can still identify a catalog item whose
        # existing mapping came from an item-master row with a SKU. Prefer a
        # legacy null-SKU match when both exist, then make the choice stable.
        statement = statement.order_by(CatalogItem.supplier_sku.is_(None).desc(), CatalogItem.id)
    return cast("CatalogItem | None", await session.scalar(statement.limit(1)))


async def _get_or_create_catalog_item(  # noqa: PLR0913, PLR0917 -- lookup key plus cache
    session: AsyncSession,
    tenant_id: UUID,
    supplier_id: UUID,
    supplier_sku: str | None,
    description: str,
    cache: RunCache,
) -> tuple[UUID, UUID | None, bool]:
    """Return ``(catalog_item_id, canonical_item_id, created)``."""

    key = (
        ("item_sku", supplier_id, supplier_sku)
        if supplier_sku is not None
        else ("item_description", supplier_id, description.strip().lower())
    )
    cached = cache.get(key)
    if cached is not _MISSING:
        item_id, canonical_item_id = cast("tuple[UUID, UUID | None]", cached)
        return item_id, canonical_item_id, False
    existing = await _find_catalog_item(session, tenant_id, supplier_id, supplier_sku, description)
    if existing is not None:
        cache.set(key, (existing.id, existing.canonical_item_id))
        return existing.id, existing.canonical_item_id, False
    item = CatalogItem.new(
        tenant_id=tenant_id,
        supplier_id=supplier_id,
        supplier_sku=supplier_sku,
        description=description,
    )
    session.add(item)
    cache.set(key, (item.id, None))
    return item.id, None, True


async def _enqueue_matching(session: AsyncSession, tenant_id: UUID) -> None:
    """Queue matching for every catalog item the import left unmapped (#672)."""

    await session.flush()
    unmapped = list(
        (
            await session.scalars(
                select(CatalogItem.id).where(
                    CatalogItem.tenant_id == tenant_id,
                    CatalogItem.canonical_item_id.is_(None),
                )
            )
        ).all()
    )
    from app.services.item_matching import enqueue_matching  # noqa: PLC0415

    await enqueue_matching(session, unmapped)


async def _next_line_no(
    session: AsyncSession,
    cache: RunCache,
    header_id: UUID,
    max_line_no: Select[tuple[int]],
) -> int:
    """Hand out line numbers from memory; read ``max(line_no)`` once per header."""

    key = ("line_no", header_id)
    current = cache.get(key)
    if current is _MISSING:
        current = await session.scalar(max_line_no) or 0
    line_no = cast("int", current) + 1
    cache.set(key, line_no)
    return line_no


async def apply_po_row(
    session: AsyncSession,
    tenant_id: UUID,
    row: NormalizedRow,
    source_type: SourceType,
    cache: RunCache,
) -> tuple[str, UUID, ImportRowOutcome]:
    """Upsert a PO header, append one line, and record its price observation."""

    supplier_id = await _get_or_create_supplier(session, tenant_id, row.supplier_name, cache)
    catalog_item_id, canonical_item_id, _ = await _get_or_create_catalog_item(
        session, tenant_id, supplier_id, row.supplier_sku, row.description, cache
    )

    order_key = ("po", row.header_number)
    order_id = cache.get(order_key)
    if order_id is _MISSING:
        order_id = await session.scalar(
            select(PurchaseOrder.id).where(
                PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.po_number == row.header_number
            )
        )
    created = order_id is None
    if order_id is None:
        source_hash = po_hash(
            {
                "po_number": row.header_number,
                "supplier_id": str(supplier_id),
                "ordered_at": row.header_date.isoformat(),
                "currency": row.currency,
            }
        )
        order = PurchaseOrder.new(
            tenant_id=tenant_id,
            supplier_id=supplier_id,
            po_number=row.header_number,
            ordered_at=row.header_date,
            currency=row.currency,
            source_hash=source_hash,
            site_id=row.site_id,
        )
        session.add(order)
        order_id = order.id
        cache.set(("line_no", order_id), 0)
    cache.set(order_key, order_id)
    order_id = cast("UUID", order_id)

    line_no = await _next_line_no(
        session,
        cache,
        order_id,
        select(func.max(PurchaseOrderLine.line_no)).where(
            PurchaseOrderLine.purchase_order_id == order_id
        ),
    )
    line = PurchaseOrderLine.new(
        tenant_id=tenant_id,
        purchase_order_id=order_id,
        line_no=line_no,
        catalog_item_id=catalog_item_id,
        description=row.description,
        quantity=row.quantity,
        unit=_DEFAULT_UNIT,
        unit_price=row.unit_price,
        tax_included=row.tax_included,
        tax_rate=row.tax_rate,
        site_id=row.site_id,
    )
    session.add(line)

    observation = PriceObservation.new(
        tenant_id=tenant_id,
        canonical_item_id=canonical_item_id,
        supplier_id=supplier_id,
        source_type=source_type,
        source_id=line.id,
        observed_at=datetime.combine(row.header_date, time.min, tzinfo=UTC),
        quoted_price=row.unit_price,
        quoted_unit=_DEFAULT_UNIT,
        quantity=row.quantity,
        currency=row.currency,
        tax_included=row.tax_included,
        tax_rate=row.tax_rate,
        site_id=row.site_id,
    )
    session.add(observation)

    outcome = ImportRowOutcome.INSERTED if created else ImportRowOutcome.UPDATED
    return "purchase_order_line", line.id, outcome


async def apply_invoice_row(
    session: AsyncSession,
    tenant_id: UUID,
    row: NormalizedRow,
    source_type: SourceType,
    cache: RunCache,
) -> tuple[str, UUID, ImportRowOutcome]:
    """Upsert an invoice header, append one line, and record its price observation."""

    supplier_id = await _get_or_create_supplier(session, tenant_id, row.supplier_name, cache)
    catalog_item_id, canonical_item_id, _ = await _get_or_create_catalog_item(
        session, tenant_id, supplier_id, row.supplier_sku, row.description, cache
    )

    invoice_key = ("invoice", supplier_id, row.header_number)
    invoice_id = cache.get(invoice_key)
    if invoice_id is _MISSING:
        invoice_id = await session.scalar(
            select(Invoice.id).where(
                Invoice.tenant_id == tenant_id,
                Invoice.supplier_id == supplier_id,
                Invoice.invoice_number == row.header_number,
            )
        )
    created = invoice_id is None
    if invoice_id is None:
        invoice = Invoice.new(
            tenant_id=tenant_id,
            supplier_id=supplier_id,
            invoice_number=row.header_number,
            issued_at=row.header_date,
            currency=row.currency,
        )
        if row.paid_at is not None:
            invoice.paid_at = row.paid_at
        session.add(invoice)
        invoice_id = invoice.id
        cache.set(("line_no", invoice_id), 0)
    cache.set(invoice_key, invoice_id)
    invoice_id = cast("UUID", invoice_id)

    line_no = await _next_line_no(
        session,
        cache,
        invoice_id,
        select(func.max(InvoiceLine.line_no)).where(InvoiceLine.invoice_id == invoice_id),
    )
    line = InvoiceLine.new(
        tenant_id=tenant_id,
        invoice_id=invoice_id,
        line_no=line_no,
        catalog_item_id=catalog_item_id,
        description=row.description,
        quantity=row.quantity,
        unit=_DEFAULT_UNIT,
        unit_price=row.unit_price,
        tax_included=row.tax_included,
        tax_rate=row.tax_rate,
        site_id=row.site_id,
    )
    session.add(line)

    observation = PriceObservation.new(
        tenant_id=tenant_id,
        canonical_item_id=canonical_item_id,
        supplier_id=supplier_id,
        source_type=source_type,
        source_id=line.id,
        observed_at=datetime.combine(row.header_date, time.min, tzinfo=UTC),
        quoted_price=row.unit_price,
        quoted_unit=_DEFAULT_UNIT,
        quantity=row.quantity,
        currency=row.currency,
        tax_included=row.tax_included,
        tax_rate=row.tax_rate,
        site_id=row.site_id,
    )
    session.add(observation)

    outcome = ImportRowOutcome.INSERTED if created else ImportRowOutcome.UPDATED
    return "invoice_line", line.id, outcome


async def apply_item_master_row(
    session: AsyncSession,
    tenant_id: UUID,
    mapped: Mapping[str, Cell],
    cache: RunCache,
) -> tuple[str, UUID, ImportRowOutcome]:
    """Upsert a supplier and its catalog item; never a canonical item or pack."""

    supplier_name = _cell_to_str(mapped.get("supplier_name"))
    if supplier_name is None:
        raise RowRejectedError(REASON_MISSING_SUPPLIER)
    description = _cell_to_str(mapped.get("description")) or ""
    supplier_sku = _cell_to_str(mapped.get("supplier_sku"))

    supplier_id = await _get_or_create_supplier(session, tenant_id, supplier_name, cache)
    catalog_item_id, _, created = await _get_or_create_catalog_item(
        session, tenant_id, supplier_id, supplier_sku, description, cache
    )
    outcome = ImportRowOutcome.INSERTED if created else ImportRowOutcome.UPDATED
    return "catalog_item", catalog_item_id, outcome


def _storage_client() -> Storage:
    return get_storage(get_settings())


async def _record_parse_failure(run: ImportRun, message: str) -> None:
    # TODO(#208): file a review_item kind "import_failed" once the review
    # queue's routing helper exists; until then this is the only record.
    get_logger().error(
        "import_parse_failed",
        import_run_id=str(run.id),
        document_id=str(run.document_id),
        error=message,
    )


def _parse_and_count(storage: Storage, key: str) -> tuple[Parsed, int]:
    """Parse the file and count its data rows in one streaming pass, as the import reads them.

    A file that turns undecodable past its first bytes fails here, before any row is written.
    """

    parsed = parse_tabular(storage, key)
    return parsed, sum(1 for _ in parsed.rows())


def _counts(counters: Mapping[ImportRowOutcome, int]) -> dict[str, int]:
    """The run's counter columns, which are named after the outcomes."""

    return {outcome.value: count for outcome, count in counters.items()}


async def _publish_progress(session: AsyncSession, run: ImportRun, **values: object) -> None:
    """Commit a running import's status and counts on their own connection.

    The run's own transaction never updates its ``import_run`` row before the end,
    so this write never waits on it (the rows' foreign keys only take a key-share lock).
    """

    async with AsyncSession(
        bind=session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
    ) as side:
        token = current_tenant_id.set(None)
        try:
            async with with_tenant(side, run.tenant_id):
                await side.execute(update(ImportRun).where(ImportRun.id == run.id).values(values))
        finally:
            current_tenant_id.reset(token)


async def _finish(session: AsyncSession, run: ImportRun, **values: object) -> None:
    """Write how the run ended in the caller's transaction, with its rows, and audit it.

    An explicit UPDATE, not ORM attributes: the ORM would skip a value equal to the
    one it loaded, even though ``_publish_progress`` has since committed another.
    The refresh hands callers (the import report) the row as written.
    """

    await session.execute(
        update(ImportRun)
        .where(ImportRun.id == run.id)
        .values(finished_at=datetime.now(UTC), **values)
    )
    await session.refresh(run)
    await _audit_finished(session, run)


async def _process_row(  # noqa: PLR0913, PLR0917 -- one keyword per row-processing input
    session: AsyncSession,
    run: ImportRun,
    mapping: ImportMapping,
    template: Template,
    tax_convention: TaxConvention,
    row_index: int,
    raw_row: Row,
    counters: dict[ImportRowOutcome, int],
    cache: RunCache,
) -> None:
    row_id = uuid7()
    mapped = _extract_mapped(mapping.column_map, raw_row)
    hash_value = row_hash(mapping.template, mapped)
    outcome = ImportRowOutcome.SKIPPED

    try:
        async with session.begin_nested():
            if "_extra" in raw_row:
                raise RowRejectedError(REASON_OVERFLOW_CELLS)

            existing = await session.scalar(
                select(ImportRow.id).where(
                    ImportRow.tenant_id == run.tenant_id,
                    ImportRow.mapping_id == run.mapping_id,
                    ImportRow.row_hash == hash_value,
                    ImportRow.outcome != ImportRowOutcome.REJECTED.value,
                )
            )
            if existing is None:
                if template == Template.ITEM_MASTER:
                    entity_type, entity_id, outcome = await apply_item_master_row(
                        session, run.tenant_id, mapped, cache
                    )
                else:
                    normalized = await _normalize_goods_row(
                        session, run.tenant_id, template, tax_convention, mapping, mapped, cache
                    )
                    applier = apply_po_row if template == Template.PO else apply_invoice_row
                    entity_type, entity_id, outcome = await applier(
                        session,
                        run.tenant_id,
                        normalized,
                        SourceType.PO if template == Template.PO else SourceType.INVOICE,
                        cache,
                    )
                session.add(
                    ImportRow.new(
                        id=row_id,
                        tenant_id=run.tenant_id,
                        import_run_id=run.id,
                        mapping_id=run.mapping_id,
                        row_index=row_index,
                        row_hash=hash_value,
                        outcome=outcome,
                        entity_type=entity_type,
                        entity_id=entity_id,
                    )
                )
            await session.flush()
        cache.commit()
        counters[outcome] += 1
    except RowRejectedError as exc:
        # The savepoint rolled back whatever this row created; forget it too.
        cache.undo()
        async with session.begin_nested():
            session.add(
                ImportRow.new(
                    id=row_id,
                    tenant_id=run.tenant_id,
                    import_run_id=run.id,
                    mapping_id=run.mapping_id,
                    row_index=row_index,
                    row_hash=hash_value,
                    outcome=ImportRowOutcome.REJECTED,
                    reason=exc.reason,
                )
            )
            await session.flush()
        counters[ImportRowOutcome.REJECTED] += 1


async def _audit_finished(session: AsyncSession, run: ImportRun) -> None:
    await audit(
        session,
        action="import.finished",
        entity_type="import_run",
        entity_id=run.id,
        after={
            "status": run.status,
            "rows_total": run.rows_total,
            "inserted": run.inserted,
            "updated": run.updated,
            "skipped": run.skipped,
            "rejected": run.rejected,
            "error": run.error,
        },
    )


async def run_import(session: AsyncSession, import_run_id: UUID) -> ImportSummary:
    """Run one import to completion, isolating each row in its own savepoint.

    Publishes the file's row total before the first row and the counts every
    ``_PROGRESS_INTERVAL`` rows; a retried run starts its counts again from zero.
    """

    run = await session.get(ImportRun, import_run_id)
    if run is None:
        raise ValueError(f"import run {import_run_id} was not found")
    mapping = await session.get(ImportMapping, run.mapping_id)
    if mapping is None:
        raise ValueError(f"import mapping {run.mapping_id} was not found")
    document = await session.get(Document, run.document_id)
    if document is None:
        raise ValueError(f"document {run.document_id} was not found")

    started_at = datetime.now(UTC)
    storage = _storage_client()
    template = Template(mapping.template)
    tax_convention = TaxConvention(mapping.tax_convention)

    try:
        parsed, rows_total = await run_in_threadpool(
            _parse_and_count, storage, document.storage_key
        )
    except TabularParseError as exc:
        await _finish(
            session,
            run,
            status=ImportStatus.FAILED.value,
            started_at=started_at,
            error=str(exc)[:4096],
        )
        await _record_parse_failure(run, str(exc))
        return ImportSummary(rows_total=0, inserted=0, updated=0, skipped=0, rejected=0)

    counters = dict.fromkeys(ImportRowOutcome, 0)
    await _publish_progress(
        session,
        run,
        status=ImportStatus.RUNNING.value,
        started_at=started_at,
        rows_total=rows_total,
        **_counts(counters),
    )
    cache = RunCache()
    row_index = 0
    for raw_row in parsed.rows():
        row_index += 1
        await _process_row(
            session, run, mapping, template, tax_convention, row_index, raw_row, counters, cache
        )
        if row_index % _PROGRESS_INTERVAL == 0:
            await _publish_progress(session, run, **_counts(counters))

    await _finish(
        session,
        run,
        status=ImportStatus.DONE.value,
        started_at=started_at,
        rows_total=row_index,
        **_counts(counters),
    )
    from app.services.normalization import enqueue_renormalize  # noqa: PLC0415

    await enqueue_renormalize(session)
    await _enqueue_matching(session, run.tenant_id)
    await session.flush()

    return ImportSummary(
        rows_total=row_index,
        inserted=counters[ImportRowOutcome.INSERTED],
        updated=counters[ImportRowOutcome.UPDATED],
        skipped=counters[ImportRowOutcome.SKIPPED],
        rejected=counters[ImportRowOutcome.REJECTED],
    )


__all__ = [
    "REASON_CURRENCY_NOT_ISO4217",
    "REASON_DATE_UNPARSEABLE",
    "REASON_MISSING_SUPPLIER",
    "REASON_OVERFLOW_CELLS",
    "REASON_QUANTITY_NOT_POSITIVE",
    "REASON_TAX_INCLUDED_UNRECOGNIZED",
    "REASON_UNIT_PRICE_NOT_NUMERIC",
    "ImportSummary",
    "NormalizedRow",
    "RowRejectedError",
    "RunCache",
    "apply_invoice_row",
    "apply_item_master_row",
    "apply_po_row",
    "normalize_name",
    "parse_tax_included",
    "row_hash",
    "run_import",
]
