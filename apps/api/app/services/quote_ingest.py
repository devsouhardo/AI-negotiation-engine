"""Write verified quote and invoice extractions as ledger rows.

Only an extraction that passed ``app.rules.quote_checks.post_check`` and was
``settle``d belongs here. Each persisted line points at the page and span it
was read from and gets one ``evidence`` row (#235). A line the ledger cannot
hold faithfully (no unit, no currency, confidence under the threshold) is
skipped with a reason, never filled with a default; the caller routes the
skips to review. The supplier is never created from model output: it is the
document's supplier or an exact normalized-name match, else nothing persists.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document
from app.models.enums import LineType
from app.models.evidence import EvidenceSourceType
from app.models.invoice import Invoice, InvoiceLine
from app.models.quote import Incoterm, QuoteLine, QuoteStatus, SupplierQuote
from app.models.supplier import Supplier
from app.rules.names import normalize_supplier_name
from app.rules.quote_checks import parse_decimal
from app.schemas.quote_extraction import (
    ExtractedLine,
    Extraction,
    InvoiceExtraction,
    QuoteExtraction,
    effective,
)
from app.services import evidence as evidence_service

CONFIDENCE_THRESHOLD = 80
_HUNDRED = Decimal(100)
_INCOTERMS = frozenset(code.value for code in Incoterm)


@dataclass(frozen=True, slots=True)
class Skipped:
    line_no: int
    reason: str


@dataclass(frozen=True, slots=True)
class Persisted:
    """What landed: the quote or invoice (None when no line could), and the skips."""

    quote: SupplierQuote | None
    invoice: Invoice | None
    skipped: tuple[Skipped, ...]


def parse_date(raw: str | None) -> date | None:
    if raw is None:
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None


def _fraction(raw: str | None) -> Decimal | None:
    """A percent as written ("20", "5%") as the fraction the normalizer expects."""

    value = parse_decimal(raw)
    return None if value is None else value / _HUNDRED


def _text(line: ExtractedLine, extraction: Extraction, field: str) -> str | None:
    value = effective(line, extraction, field)
    return value if isinstance(value, str) else None


def _tax_included(line: ExtractedLine, extraction: Extraction) -> bool | None:
    return {"true": True, "false": False}.get(_text(line, extraction, "tax_included") or "")


def _incoterm(line: ExtractedLine, extraction: Extraction) -> str | None:
    raw = _text(line, extraction, "incoterm")
    if raw is None:
        return None
    code = raw.strip().upper()
    return code if code in _INCOTERMS else None


@dataclass(frozen=True, slots=True)
class _Keep:
    """A line the ledger can hold, with the values that must not be null resolved."""

    line_no: int
    line: ExtractedLine
    unit: str
    currency: str
    price: Decimal


def _keep_or_skip(  # noqa: PLR0911 -- each missing ledger fact has its own reason
    line_no: int, line: ExtractedLine, header_currency: str | None, *, needs_quantity: bool
) -> _Keep | Skipped:
    currency = line.currency or header_currency
    price = parse_decimal(line.quoted_price)
    if line.confidence < CONFIDENCE_THRESHOLD:
        return Skipped(line_no, f"confidence {line.confidence}")
    if line.quoted_unit is None:
        return Skipped(line_no, "unit_unresolved")
    if currency is None:
        return Skipped(line_no, "currency_unresolved")
    if price is None:
        return Skipped(line_no, "price_unresolved")
    if line.line_type == "goods" and price <= 0:
        return Skipped(line_no, "goods_price_not_positive")
    if needs_quantity and parse_decimal(line.quantity) is None:
        return Skipped(line_no, "quantity_missing")
    if line.line_type == "goods":
        # A tiered quote often states only its minimum priced quantity; that is
        # the quantity basis available for a per-order freight allocation.
        quantity = parse_decimal(line.quantity) or parse_decimal(line.min_quantity)
        if quantity is None or quantity <= 0:
            return Skipped(line_no, "goods_quantity_missing")
    return _Keep(line_no, line, line.quoted_unit, currency, price)


def _split(extraction: Extraction, *, needs_quantity: bool) -> tuple[list[_Keep], list[Skipped]]:
    keep: list[_Keep] = []
    skipped: list[Skipped] = []
    for line_no, line in enumerate(extraction.lines, start=1):
        outcome = _keep_or_skip(line_no, line, extraction.currency, needs_quantity=needs_quantity)
        if isinstance(outcome, _Keep):
            keep.append(outcome)
        else:
            skipped.append(outcome)
    return keep, skipped


async def resolve_supplier(
    session: AsyncSession, document: Document, supplier_name: str | None
) -> UUID | None:
    """The document's supplier, else the tenant's supplier with exactly this normalized name."""

    if document.supplier_id is not None:
        return document.supplier_id
    if supplier_name is None or not supplier_name.strip():
        return None
    supplier_id: UUID | None = await session.scalar(
        select(Supplier.id).where(
            Supplier.tenant_id == document.tenant_id,
            Supplier.normalized_name == normalize_supplier_name(supplier_name),
        )
    )
    return supplier_id


async def _evidence_for(
    session: AsyncSession, source_type: EvidenceSourceType, source_id: UUID, line: ExtractedLine
) -> None:
    span = line.evidence
    await evidence_service.create(
        session,
        source_type=source_type,
        source_id=source_id,
        quoted_text=span.quoted_text,
        page=span.page,
        span={"start": span.char_start, "end": span.char_end},
    )


async def persist_quote(
    session: AsyncSession, document: Document, extraction: QuoteExtraction, *, supplier_id: UUID
) -> Persisted:
    """Write the quote and every line the ledger can hold; report the rest as skipped."""

    keep, skipped = _split(extraction, needs_quantity=False)
    if not keep:
        return Persisted(None, None, tuple(skipped))

    quote = SupplierQuote.new(
        tenant_id=document.tenant_id,
        supplier_id=supplier_id,
        document_id=document.id,
        reference=extraction.quote_reference,
        # The date the quote states, else the date APRON received the document: a fact, not a guess.
        quoted_at=parse_date(extraction.quote_date) or document.created_at.date(),
        valid_until=parse_date(extraction.valid_until),
        currency=extraction.currency or keep[0].currency,
        status=QuoteStatus.EXTRACTED if not skipped else QuoteStatus.REVIEW,
    )
    session.add(quote)
    await session.flush()
    for kept in keep:
        line = kept.line
        row = QuoteLine.new(
            tenant_id=document.tenant_id,
            supplier_quote_id=quote.id,
            line_no=kept.line_no,
            line_type=LineType(line.line_type),
            supplier_description=line.description,
            supplier_sku=line.supplier_sku,
            quoted_price=kept.price,
            quoted_unit=kept.unit,
            pack_name=line.pack_description,
            pack_qty_claimed=parse_decimal(line.pack_quantity),
            quantity=parse_decimal(line.quantity)
            or parse_decimal(_text(line, extraction, "min_quantity")),
            min_quantity=parse_decimal(_text(line, extraction, "min_quantity")),
            currency=kept.currency,
            tax_included=_tax_included(line, extraction),
            tax_rate=_fraction(_text(line, extraction, "tax_rate")),
            freight_amount=parse_decimal(_text(line, extraction, "freight_amount")),
            discount_amount=parse_decimal(line.discount_amount),
            discount_pct=_fraction(line.discount_pct),
            incoterm=_incoterm(line, extraction),
            payment_terms=_text(line, extraction, "payment_terms"),
            effective_date=parse_date(line.effective_date) or parse_date(extraction.quote_date),
            evidence_document_id=document.id,
            evidence_page=line.evidence.page,
            evidence_span=line.evidence.quoted_text,
            evidence_offsets={
                "char_start": line.evidence.char_start,
                "char_end": line.evidence.char_end,
            },
            extraction_confidence=Decimal(line.confidence) / _HUNDRED,
            meta=line.meta,
        )
        session.add(row)
        await session.flush()
        await _evidence_for(session, EvidenceSourceType.QUOTE_LINE, row.id, line)
    return Persisted(quote, None, tuple(skipped))


async def persist_invoice(
    session: AsyncSession, document: Document, extraction: InvoiceExtraction, *, supplier_id: UUID
) -> Persisted:
    """Write the invoice and every line with a quantity, unit and price; skip the rest."""

    issued_at = parse_date(extraction.issued_at)
    if not extraction.invoice_number:
        return Persisted(None, None, (Skipped(0, "invoice_number_missing"),))
    if issued_at is None:
        return Persisted(None, None, (Skipped(0, "issued_at_unresolved"),))
    keep, skipped = _split(extraction, needs_quantity=True)
    if not keep:
        return Persisted(None, None, tuple(skipped))

    invoice = Invoice.new(
        tenant_id=document.tenant_id,
        supplier_id=supplier_id,
        invoice_number=extraction.invoice_number,
        issued_at=issued_at,
        currency=extraction.currency or keep[0].currency,
        document_id=document.id,
    )
    session.add(invoice)
    await session.flush()
    for kept in keep:
        line = kept.line
        quantity = parse_decimal(line.quantity)
        if quantity is None:  # _keep_or_skip already required one; keeps the type narrow
            continue
        row = InvoiceLine.new(
            tenant_id=document.tenant_id,
            invoice_id=invoice.id,
            line_no=kept.line_no,
            description=line.description,
            quantity=quantity,
            unit=kept.unit,
            unit_price=kept.price,
            line_type=LineType(line.line_type),
            tax_included=_tax_included(line, extraction),
            tax_rate=_fraction(_text(line, extraction, "tax_rate")),
            meta=line.meta,
        )
        session.add(row)
        await session.flush()
        await _evidence_for(session, EvidenceSourceType.INVOICE_LINE, row.id, line)
    return Persisted(None, invoice, tuple(skipped))


__all__ = [
    "CONFIDENCE_THRESHOLD",
    "Persisted",
    "Skipped",
    "parse_date",
    "persist_invoice",
    "persist_quote",
    "resolve_supplier",
]
