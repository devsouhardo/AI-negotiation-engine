"""The extract job end to end (#225): verified lines land with spans, the rest goes to review."""

import importlib
import json
from decimal import Decimal
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest
from app.ai.errors import ModelRefused
from app.db.tenant import with_tenant
from app.integrations.pdf import Page
from app.jobs.extract_document import extract_document
from app.models.document import Document, DocumentKind, DocumentStatus, set_status_and_audit
from app.models.evidence import Evidence
from app.models.invoice import Invoice, InvoiceLine
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewItem, ReviewKind
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.rules.names import normalize_supplier_name
from app.schemas.quote_extraction import (
    ExtractedLine,
    InvoiceExtraction,
    QuoteExtraction,
    SpanRef,
)
from app.services.review import route_to_review
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

GOLDEN = Path(__file__).parents[1] / "golden" / "extract_quote" / "cases"

PAGE_TEXT = (
    "QUOTATION Q-1\nAcme Supply\nPrices in USD, excluding tax. DAP Oakland. Net 30.\n\n"
    "Widget, blue    100 each    2.50 / each    250.00\n"
    "Widget, red     40 each     3.00 / each    120.00\n"
)


class _FakeProvider:
    def __init__(self, value: QuoteExtraction | InvoiceExtraction | None) -> None:
        self.value = value

    async def complete_structured(self, **kwargs: object) -> object:
        del kwargs
        if self.value is None:
            raise ModelRefused("model refused response: SAFETY")
        return type("Result", (), {"value": self.value})()


def _span(text: str) -> SpanRef:
    # Offsets are deliberately wrong: settle() must repair them from the quoted text.
    return SpanRef(page=1, char_start=0, char_end=1, quoted_text=text)


def _line(
    description: str, price: str, quantity: str, total: str, *, confidence: int = 95
) -> ExtractedLine:
    row = next(line for line in PAGE_TEXT.splitlines() if line.startswith(description))
    return ExtractedLine(
        description=description,
        quoted_price=price,
        quoted_unit="each",
        quantity=quantity,
        line_total=total,
        currency="USD",
        tax_included="false",
        confidence=confidence,
        evidence=_span(row),
    )


def _extraction(*lines: ExtractedLine, supplier: str = "Acme Supply") -> QuoteExtraction:
    return QuoteExtraction(
        supplier_name=supplier,
        currency="USD",
        incoterm="DAP",
        payment_terms="Net 30",
        lines=list(lines),
    )


async def _setup(
    db: AsyncSession,
    label: str,
    *,
    kind: str = DocumentKind.QUOTE.value,
    supplier: str = "Acme Supply",
) -> tuple[Tenant, Document]:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(name=f"Extract {label} {suffix}", auth_org_id=f"extract-{label}-{suffix}")
    db.add(tenant)
    await db.flush()
    await db.commit()
    document = Document.new(
        tenant_id=tenant.id,
        storage_key=f"tenants/{tenant.id}/documents/{suffix}/document.pdf",
        filename="document.pdf",
        mime="application/pdf",
        size=100,
        sha256=uuid4().hex,
        source="upload",
        kind=kind,
        status=DocumentStatus.CLASSIFIED.value,
        meta={},
    )
    async with with_tenant(db, tenant.id):
        db.add(
            Supplier.new(
                tenant_id=tenant.id,
                name=supplier,
                normalized_name=normalize_supplier_name(supplier),
            )
        )
        db.add(document)
        await db.flush()
    return tenant, document


def _patch(
    monkeypatch: pytest.MonkeyPatch, provider: object, pages: list[Page] | None = None
) -> None:
    async def load_pages(document: Document) -> list[Page]:
        del document
        return pages if pages is not None else [Page(number=1, text=PAGE_TEXT, words=[])]

    monkeypatch.setattr("app.jobs.embed_document.pages_for_document", load_pages)
    monkeypatch.setattr("app.jobs.extract_document._provider", lambda session: provider)


def _stage_status(document: Document) -> object:
    pipeline = cast("dict[str, dict[str, object]]", document.meta["pipeline"])
    return pipeline["extract"]["status"]


async def _run(db: AsyncSession, tenant: Tenant, document: Document) -> None:
    async with with_tenant(db, tenant.id):
        await extract_document(db, {"document_id": str(document.id)})
        await db.refresh(document)


async def _rows[T](db: AsyncSession, tenant: Tenant, model: type[T]) -> list[T]:
    async with with_tenant(db, tenant.id):
        return list(await db.scalars(select(model)))


@pytest.mark.gate
@pytest.mark.asyncio
async def test_persists_quote_lines_with_spans(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, document = await _setup(db, "persist")
    _patch(
        monkeypatch,
        _FakeProvider(
            _extraction(
                _line("Widget, blue", "2.50", "100", "250.00"),
                _line("Widget, red", "3.00", "40", "120.00"),
            )
        ),
    )
    await _run(db, tenant, document)

    assert document.status == DocumentStatus.EXTRACTED.value
    [quote] = await _rows(db, tenant, SupplierQuote)
    assert quote.document_id == document.id
    # The file named its supplier, and the document records how it matched (#784).
    assert document.supplier_id == quote.supplier_id
    assert document.meta["supplier_match"] == "file"
    assert quote.currency == "USD"
    assert quote.status == "extracted"
    lines = sorted(await _rows(db, tenant, QuoteLine), key=lambda row: row.line_no)
    assert [(row.supplier_description, row.quoted_price, row.quantity) for row in lines] == [
        ("Widget, blue", Decimal("2.50"), Decimal("100")),
        ("Widget, red", Decimal("3.00"), Decimal("40")),
    ]
    blue = lines[0]
    assert blue.incoterm == "DAP" and blue.payment_terms == "Net 30"
    assert blue.tax_included is False
    assert blue.evidence_document_id == document.id and blue.evidence_page == 1
    assert blue.evidence_offsets is not None
    start, end = blue.evidence_offsets["char_start"], blue.evidence_offsets["char_end"]
    assert isinstance(start, int) and isinstance(end, int)
    assert PAGE_TEXT[start:end] == blue.evidence_span
    evidence = await _rows(db, tenant, Evidence)
    assert {(row.source_type, row.source_id) for row in evidence} == {
        ("quote_line", row.id) for row in lines
    }
    assert await _rows(db, tenant, ReviewItem) == []
    assert _stage_status(document) == "completed"


@pytest.mark.gate
@pytest.mark.asyncio
async def test_check_failure_routes_to_review_without_persisting(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, document = await _setup(db, "fail")
    # The page itself prints a wrong total; a faithful extraction must still be refused.
    wrong_row = "Widget, blue    100 each    2.50 / each    260.00"
    line = _line("Widget, blue", "2.50", "100", "260.00")
    line = line.model_copy(update={"evidence": _span(wrong_row)})
    page = Page(number=1, text=PAGE_TEXT.replace("250.00", "260.00"), words=[])
    _patch(monkeypatch, _FakeProvider(_extraction(line)), pages=[page])
    await _run(db, tenant, document)

    assert document.status == DocumentStatus.REVIEW.value
    assert await _rows(db, tenant, SupplierQuote) == []
    assert await _rows(db, tenant, QuoteLine) == []
    [review] = await _rows(db, tenant, ReviewItem)
    assert review.kind == "low_confidence_extraction"
    assert review.reason == "extraction_checks: total_mismatch"
    assert document.meta["extraction_failures"] == ["line 1: total_mismatch (100 x 2.50 != 260.00)"]
    kept = cast("dict[str, list[dict[str, object]]]", document.meta["extraction"])
    assert kept["lines"][0]["quoted_price"] == "2.50"
    assert _stage_status(document) == "review"


@pytest.mark.gate
@pytest.mark.asyncio
async def test_low_confidence_line_to_review_others_persist(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, document = await _setup(db, "lowconf")
    _patch(
        monkeypatch,
        _FakeProvider(
            _extraction(
                _line("Widget, blue", "2.50", "100", "250.00"),
                _line("Widget, red", "3.00", "40", "120.00", confidence=60),
            )
        ),
    )
    await _run(db, tenant, document)

    assert document.status == DocumentStatus.EXTRACTED.value
    [quote] = await _rows(db, tenant, SupplierQuote)
    assert quote.status == "review"
    [line] = await _rows(db, tenant, QuoteLine)
    assert line.supplier_description == "Widget, blue"
    assert line.extraction_confidence == Decimal("0.950")
    [review] = await _rows(db, tenant, ReviewItem)
    assert review.reason == "lines_skipped: line 2: confidence 60"


@pytest.mark.asyncio
async def test_meridian_quote_yields_0_55_inc_vat_exw_freight_30(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real prompt and the recorded gloves_meridian cassette, through the job."""

    tenant, document = await _setup(db, "meridian", supplier="Meridian Supplies")
    case = json.loads((GOLDEN / "gloves_meridian.json").read_text())
    pages = [Page(number=p["number"], text=p["text"], words=[]) for p in case["pages"]]

    async def load_pages(_document: Document) -> list[Page]:
        return pages

    monkeypatch.setattr("app.jobs.embed_document.pages_for_document", load_pages)
    monkeypatch.setenv("AI_CASSETTES", "replay")
    await _run(db, tenant, document)

    assert document.status == DocumentStatus.EXTRACTED.value, document.meta
    [line] = await _rows(db, tenant, QuoteLine)
    assert line.quoted_price == Decimal("0.55")
    assert line.quoted_unit == "each"
    assert line.tax_included is True
    assert line.tax_rate == Decimal("0.2")
    assert line.incoterm == "EXW"
    assert line.freight_amount == Decimal("30")
    assert line.min_quantity == Decimal("1000")
    assert line.currency == "USD"


@pytest.mark.asyncio
async def test_unknown_supplier_routes_to_review(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, document = await _setup(db, "supplier")
    _patch(
        monkeypatch,
        _FakeProvider(
            _extraction(_line("Widget, blue", "2.50", "100", "250.00"), supplier="Nobody Ltd")
        ),
    )
    await _run(db, tenant, document)
    assert document.status == DocumentStatus.REVIEW.value
    assert await _rows(db, tenant, SupplierQuote) == []
    [review] = await _rows(db, tenant, ReviewItem)
    assert review.reason == "supplier_unresolved"


@pytest.mark.asyncio
async def test_model_refusal_routes_to_review(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, document = await _setup(db, "refused")
    _patch(monkeypatch, _FakeProvider(None))
    await _run(db, tenant, document)
    assert document.status == DocumentStatus.REVIEW.value
    [review] = await _rows(db, tenant, ReviewItem)
    assert review.reason == "model_refused"


@pytest.mark.asyncio
async def test_invoice_persists_lines(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    tenant, document = await _setup(db, "invoice", kind=DocumentKind.INVOICE.value)
    extraction = InvoiceExtraction(
        supplier_name="Acme Supply",
        currency="USD",
        invoice_number="INV-42",
        issued_at="2026-08-01",
        lines=[_line("Widget, blue", "2.50", "100", "250.00")],
    )
    _patch(monkeypatch, _FakeProvider(extraction))
    await _run(db, tenant, document)

    assert document.status == DocumentStatus.EXTRACTED.value
    [invoice] = await _rows(db, tenant, Invoice)
    assert (invoice.invoice_number, invoice.document_id) == ("INV-42", document.id)
    [line] = await _rows(db, tenant, InvoiceLine)
    assert (line.quantity, line.unit, line.unit_price) == (Decimal("100"), "each", Decimal("2.50"))
    [evidence] = await _rows(db, tenant, Evidence)
    assert (evidence.source_type, evidence.source_id) == ("invoice_line", line.id)


@pytest.mark.asyncio
async def test_po_pdf_does_not_open_review_item(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing to extract from a PO is not a human decision (#597)."""

    tenant, document = await _setup(db, "po", kind=DocumentKind.PO.value)
    _patch(monkeypatch, _FakeProvider(None))
    await _run(db, tenant, document)
    assert document.status == DocumentStatus.CLASSIFIED.value
    assert await _rows(db, tenant, ReviewItem) == []


@pytest.mark.asyncio
async def test_migration_dismisses_existing_nothing_to_extract_items(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    dismiss = importlib.import_module(
        "app.migrations.versions.20261007_0597_dismiss_nothing_to_extract"
    )
    tenant, document = await _setup(db, "backfill-597", kind=DocumentKind.PO.value)
    async with with_tenant(db, tenant.id):
        # What the extract stage left behind before #597.
        await set_status_and_audit(
            db, document, DocumentStatus.REVIEW, reason="extractor_not_implemented"
        )
        await route_to_review(
            db,
            kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
            subject_type="document",
            subject_id=document.id,
            reason="extractor_not_implemented",
        )
        await db.flush()
    monkeypatch.setenv("ALLOW_UNSCOPED", "1")

    await db.execute(text(dismiss._DISMISS))

    review_status = await db.scalar(
        text("SELECT status FROM review_item WHERE subject_id = :id"), {"id": document.id}
    )
    document_status = await db.scalar(
        text("SELECT status FROM document WHERE id = :id"), {"id": document.id}
    )
    assert (review_status, document_status) == ("dismissed", DocumentStatus.CLASSIFIED.value)


COVERS: list[str] = []
