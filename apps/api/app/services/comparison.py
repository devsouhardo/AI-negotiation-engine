"""Compose stored normalization and comparison rules into one comparison.

No normalization is computed here: every landed price, assumption, and
unresolved reason is read from what the normalize job (#231) already
persisted on ``QuoteLine``. What *is* computed here, live, is whether two
already-normalized prices may be compared (``can_compare``, #229) and what
confidence that comparison deserves (``assess``, #230) -- both depend on
buyer policy (typical order quantity, cross-site policy) that cannot be
baked into a stored row ahead of time.

Baseline selection is ``services.baseline.for_item`` (#236): latest paid
invoice, same site, same pack, inside a window, then PO, then catalog, else
``NoBaseline``. That pure rule only returns the chosen observation's id and
price; this module re-fetches the full row for the supplier, incoterm and
site fields ``can_compare`` needs.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.guard import current_tenant_id
from app.errors import NotFound, ValidationFailed
from app.models.enums import LineType
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.quote import QuoteLine, SupplierQuote
from app.models.rfq import Rfq
from app.models.site import Site
from app.models.supplier import Supplier
from app.models.tenant_settings import TenantSettings
from app.rules.baseline import NoBaseline
from app.rules.compare import (
    Blocked,
    BlockReason,
    Candidate,
    Comparable,
    ComparePolicy,
    can_compare,
    naive_ratio,
)
from app.rules.confidence import Confidence, assess
from app.rules.display import quantity
from app.rules.savings import format_money, identified, quantize
from app.rules.types import Assumption, NormalizedPrice, Unresolved
from app.schemas.compare import (
    CompareAssumption,
    CompareBaseline,
    CompareInputCell,
    CompareInputRow,
    CompareNormalized,
    CompareRawQuote,
    CompareRow,
    CompareSupplier,
    Comparison,
)
from app.services import baseline as baseline_service

_PCT_PLACES = Decimal("0.1")
_HUNDRED = Decimal("100")
_TRAILING_MONTHS_DAYS = 365

_INPUT_LABELS: tuple[tuple[str, BlockReason | None], ...] = (
    ("tax", BlockReason.TAX_UNRESOLVED),
    ("unit / pack", BlockReason.PACK_UNRESOLVED),
    ("quantity tier", BlockReason.TIER_INCOMPATIBLE),
    ("currency / FX", BlockReason.FX_UNAVAILABLE),
    ("freight / incoterm", BlockReason.INCOTERM_MATERIAL_DIFFERENCE),
    ("payment terms", None),
    ("site", BlockReason.SITE_MISMATCH),
    ("line types", None),
)


@dataclass(frozen=True, slots=True)
class _Entry:
    """A quote line and the supplier it belongs to, gathered for one compare."""

    line: QuoteLine
    supplier: Supplier
    reference: str | None


@dataclass(frozen=True, slots=True)
class _Baseline:
    observation: PriceObservation
    supplier: Supplier | None
    source_reference: str


def _delta_pct(price: Decimal, baseline_price: Decimal) -> Decimal | None:
    if baseline_price == 0:
        return None
    return ((price - baseline_price) / baseline_price * _HUNDRED).quantize(
        _PCT_PLACES, rounding=ROUND_HALF_EVEN
    )


def _naive_saving(
    naive_number: Decimal, naive_baseline: Decimal, volume: Decimal, currency: str
) -> Decimal:
    delta = naive_baseline - naive_number
    return quantize(delta * volume, currency) if delta > 0 else Decimal("0")


def _reconstruct_normalized(row: QuoteLine) -> NormalizedPrice | Unresolved:
    """Rebuild the shape ``can_compare`` needs from what is stored on the row.

    Only ``landed_unit_price`` and ``assumptions`` are read by the rules this
    feeds, so the other ``NormalizedPrice`` fields are filled with
    placeholders that never leave this function.
    """

    if (
        row.normalization_status == NormalizationStatus.NORMALIZED.value
        and row.normalized_unit_price is not None
    ):
        assumptions = tuple(
            Assumption(code=item["code"], detail=item["detail"]) for item in row.assumptions
        )
        return NormalizedPrice(
            unit_price_ex_tax=Decimal("0"),
            freight_per_unit=Decimal("0"),
            discount_per_unit=Decimal("0"),
            landed_unit_price=row.normalized_unit_price,
            currency=row.currency,
            fx_rate=row.fx_rate if row.fx_rate is not None else Decimal("1"),
            fx_rate_date=(
                row.fx_rate_date if row.fx_rate_date is not None else datetime.now(UTC).date()
            ),
            fx_source="stored",
            assumptions=assumptions,
        )
    return Unresolved(reasons=tuple(row.unresolved_reasons))


async def _rfq_or_404(session: AsyncSession, rfq_id: UUID) -> Rfq:
    rfq = await session.scalar(select(Rfq).options(selectinload(Rfq.lines)).where(Rfq.id == rfq_id))
    if rfq is None:
        raise NotFound(f"RFQ {rfq_id} was not found")
    return rfq


async def _item_or_404(session: AsyncSession, item_id: UUID) -> CanonicalItem:
    item = await session.get(CanonicalItem, item_id)
    if item is None:
        raise NotFound(f"Canonical item {item_id} was not found")
    return item


async def _resolve_item(
    session: AsyncSession, *, rfq_id: UUID | None, canonical_item_id: UUID | None
) -> tuple[UUID, list[_Entry]]:
    """Find the canonical item and its candidate quote lines for either mode."""

    if rfq_id is not None:
        rfq = await _rfq_or_404(session, rfq_id)
        if not rfq.lines:
            raise NotFound(f"RFQ {rfq_id} has no lines")
        item_id = min(rfq.lines, key=lambda line: line.line_no).canonical_item_id
        entries = await _rfq_entries(session, rfq_id, item_id)
        return item_id, entries

    if canonical_item_id is not None:
        await _item_or_404(session, canonical_item_id)
        entries = await _item_entries(session, canonical_item_id)
        return canonical_item_id, entries

    raise ValidationFailed("either rfq_id or canonical_item_id is required")


async def _rfq_entries(
    session: AsyncSession, rfq_id: UUID, canonical_item_id: UUID
) -> list[_Entry]:
    rows = (
        await session.execute(
            select(QuoteLine, Supplier, SupplierQuote.reference)
            .join(SupplierQuote, SupplierQuote.id == QuoteLine.supplier_quote_id)
            .join(Supplier, Supplier.id == SupplierQuote.supplier_id)
            .where(
                SupplierQuote.rfq_id == rfq_id,
                QuoteLine.canonical_item_id == canonical_item_id,
                QuoteLine.line_type == LineType.GOODS.value,
            )
            .order_by(QuoteLine.line_no, SupplierQuote.reference)
        )
    ).all()
    return [_Entry(line=row[0], supplier=row[1], reference=row[2]) for row in rows]


async def _item_entries(session: AsyncSession, canonical_item_id: UUID) -> list[_Entry]:
    """Every supplier's latest quote line for one item, across whichever RFQs."""

    rows = (
        await session.execute(
            select(QuoteLine, Supplier, SupplierQuote.reference)
            .join(SupplierQuote, SupplierQuote.id == QuoteLine.supplier_quote_id)
            .join(Supplier, Supplier.id == SupplierQuote.supplier_id)
            .where(
                QuoteLine.canonical_item_id == canonical_item_id,
                QuoteLine.line_type == LineType.GOODS.value,
            )
            .order_by(SupplierQuote.supplier_id, SupplierQuote.quoted_at.desc())
        )
    ).all()
    latest: dict[UUID, _Entry] = {}
    for quote_line, supplier, reference in rows:
        entry = _Entry(line=quote_line, supplier=supplier, reference=reference)
        latest.setdefault(supplier.id, entry)
    return list(latest.values())


async def _baseline_observation(
    session: AsyncSession, tenant_id: UUID, observation_id: UUID
) -> _Baseline:
    """Re-fetch the full row for the observation ``rules.baseline.select`` chose.

    The pure rule only returns an id and a price; the supplier, incoterm and
    site fields ``can_compare`` needs live on the row itself. A left join to
    ``Invoice`` supplies a human-readable reference when the baseline is
    invoice-sourced; PO and catalog observations have no such record yet, so
    they fall back to a synthetic label built from the source type.
    """

    row = (
        await session.execute(
            select(PriceObservation, Invoice.invoice_number)
            .outerjoin(InvoiceLine, InvoiceLine.id == PriceObservation.source_id)
            .outerjoin(Invoice, Invoice.id == InvoiceLine.invoice_id)
            .where(
                PriceObservation.tenant_id == tenant_id,
                PriceObservation.id == observation_id,
            )
        )
    ).first()
    if row is None:
        raise NotFound(f"baseline observation {observation_id} was not found")
    observation, invoice_number = row
    supplier = await session.get(Supplier, observation.supplier_id)
    reference = invoice_number or f"{observation.source_type}:{observation.id}"
    return _Baseline(observation=observation, supplier=supplier, source_reference=reference)


async def _annual_volume(
    session: AsyncSession, tenant_id: UUID, canonical_item_id: UUID, as_of: datetime
) -> Decimal:
    """Sum genuinely invoice-backed quantities over the trailing 12 months.

    PO volume is not rolled up yet: the seed's own PO-sourced rows are not
    backed by a real ``PurchaseOrderLine`` either, so there is nothing
    genuine to read for that source type yet.
    """

    window_start = as_of - timedelta(days=_TRAILING_MONTHS_DAYS)
    total = await session.scalar(
        select(func.coalesce(func.sum(PriceObservation.quantity), 0))
        .select_from(PriceObservation)
        .join(InvoiceLine, InvoiceLine.id == PriceObservation.source_id)
        .where(
            PriceObservation.tenant_id == tenant_id,
            PriceObservation.canonical_item_id == canonical_item_id,
            PriceObservation.source_type == SourceType.INVOICE.value,
            PriceObservation.observed_at >= window_start,
            PriceObservation.observed_at <= as_of,
        )
    )
    return Decimal(total or 0)


def _raw_quote(row: QuoteLine) -> CompareRawQuote:
    return CompareRawQuote(
        quoted_price=row.quoted_price,
        quoted_unit=row.quoted_unit,
        currency=row.currency,
        pack_name=row.pack_name,
        pack_qty_claimed=row.pack_qty_claimed,
        tax_included=row.tax_included,
        tax_rate=row.tax_rate,
        incoterm=row.incoterm,
        freight_amount=row.freight_amount,
        min_quantity=row.min_quantity,
        payment_terms=row.payment_terms,
    )


def _pending_row(entry: _Entry) -> CompareRow:
    row = entry.line
    return CompareRow(
        supplier=CompareSupplier(id=entry.supplier.id, name=entry.supplier.name),
        quote_reference=entry.reference,
        raw=_raw_quote(row),
        naive_number=row.quoted_price,
        naive_saving=Decimal("0"),
        normalized=None,
        blocked_reasons=[],
        confidence=None,
        assumptions=[],
        delta_pct=None,
        status="pending",
    )


def _compare_row(  # noqa: PLR0913 -- one row needs the full comparison context
    entry: _Entry,
    *,
    baseline_candidate: Candidate,
    baseline_price: Decimal,
    naive_baseline: Decimal,
    naive_baseline_currency: str,
    policy: ComparePolicy,
    base_ccy: str,
) -> tuple[CompareRow, tuple[BlockReason | str, ...]]:
    row = entry.line
    candidate = Candidate(
        normalized=_reconstruct_normalized(row),
        quantity_tier=(row.min_quantity or Decimal("0"), None),
        incoterm=row.incoterm,
        site_id=None if row.site_id is None else str(row.site_id),
    )
    result = can_compare(candidate, baseline_candidate, policy)
    confidence = assess(result, evidence_complete=not row.stale)
    reasons = result.reasons if isinstance(result, Blocked) else ()

    normalized_view: CompareNormalized | None = None
    delta_pct: Decimal | None = None
    if row.normalized_unit_price is not None:
        # Stored precision, unrounded: the saving multiplies this exact figure
        # and display rounding is the screen's job (#632, #620).
        landed = row.normalized_unit_price
        normalized_view = CompareNormalized(
            unit_price_ex_tax=row.unit_price_ex_tax,
            freight_per_unit=row.freight_per_unit,
            discount_per_unit=row.discount_per_unit,
            landed_unit_price=landed,
            currency=base_ccy,
            fx_rate=row.fx_rate,
            fx_rate_date=row.fx_rate_date,
        )
        delta_pct = _delta_pct(landed, baseline_price)

    assumptions = (
        [CompareAssumption(code=a.code, detail=a.detail) for a in result.assumptions]
        if isinstance(result, Comparable)
        else []
    )

    compare_row = CompareRow(
        supplier=CompareSupplier(id=entry.supplier.id, name=entry.supplier.name),
        quote_reference=entry.reference,
        raw=_raw_quote(row),
        naive_number=row.quoted_price,
        naive_saving=_naive_saving(
            row.quoted_price, naive_baseline, policy.typical_order_quantity, row.currency
        ),
        naive_ratio=naive_ratio(
            naive_baseline, naive_baseline_currency, row.quoted_price, row.currency
        ),
        normalized=normalized_view,
        blocked_reasons=[str(reason) for reason in reasons],
        confidence=confidence.value,
        assumptions=assumptions,
        delta_pct=delta_pct,
        status="blocked" if reasons else "comparable",
    )
    return compare_row, reasons


def _candidates(rows: list[CompareRow], baseline_supplier_id: UUID) -> list[CompareRow]:
    """The comparable, non-unverified rows from a *different* supplier.

    The baseline's own supplier is excluded: re-quoting yourself is not a
    switching opportunity, and the screen's own worked example (Meridian,
    not Apex, becomes "best" despite Apex's row landing lower) only makes
    sense once the baseline supplier is out of contention.
    """

    candidates = [
        row
        for row in rows
        if row.status == "comparable"
        and row.confidence != Confidence.UNVERIFIED.value
        and row.normalized is not None
        and row.supplier.id != baseline_supplier_id
    ]
    return candidates


def _best(
    rows: list[CompareRow], baseline_supplier_id: UUID, baseline_price: Decimal
) -> CompareRow | None:
    """The cheapest candidate that lands below the baseline.

    A dearer quote is not a "best" one: naming it produced a negative saving
    worded as "below baseline" (#625).
    """

    cheaper = [
        row
        for row in _candidates(rows, baseline_supplier_id)
        if row.normalized is not None and row.normalized.landed_unit_price < baseline_price
    ]
    if not cheaper:
        return None
    return min(cheaper, key=lambda row: row.normalized.landed_unit_price)  # type: ignore[union-attr]


def _savings_per_year(
    best: CompareRow | None, baseline_price: Decimal, annual_volume: Decimal, currency: str
) -> Decimal | None:
    """The best row's saving, by the same rule the opportunity uses (#632)."""

    if best is None or best.normalized is None:
        return None
    return identified(baseline_price, best.normalized.landed_unit_price, annual_volume, currency)


async def _site_names(session: AsyncSession, entries: list[_Entry]) -> dict[UUID, str]:
    site_ids = {entry.line.site_id for entry in entries if entry.line.site_id is not None}
    if not site_ids:
        return {}
    rows = await session.execute(select(Site.id, Site.name).where(Site.id.in_(site_ids)))
    return {row.id: row.name for row in rows}


def _input_value(  # noqa: PLR0911 -- one branch per input row
    label: str, row: QuoteLine, base_ccy: str, site_names: dict[UUID, str]
) -> str | None:
    if label == "tax":
        if row.tax_included is None:
            return None
        rate = (row.tax_rate or Decimal("0")) * 100
        return f"{'incl' if row.tax_included else 'ex'} {rate.quantize(Decimal('1'))}%"
    if label == "unit / pack":
        return row.pack_name or row.quoted_unit
    if label == "quantity tier":
        return None if row.min_quantity is None else f"{quantity(row.min_quantity)}+"
    if label == "currency / FX":
        if row.currency == base_ccy or row.fx_rate is None or row.fx_rate_date is None:
            return row.currency
        rate_text = format(row.fx_rate.normalize(), "f")
        return f"{row.currency} @{rate_text} ECB {row.fx_rate_date:%m-%d}"
    if label == "freight / incoterm":
        freight = (
            f"+{format_money(row.freight_amount, row.currency)}" if row.freight_amount else "incl."
        )
        return f"{row.incoterm or ''} {freight}".strip()
    if label == "payment terms":
        return row.payment_terms
    if label == "site":
        # The site's name, never its id (#621).
        return None if row.site_id is None else site_names.get(row.site_id, "Unknown site")
    if label == "line types":
        return row.line_type
    return None


def _build_inputs(
    entries: list[_Entry],
    reasons_by_line: dict[UUID, tuple[BlockReason | str, ...]],
    base_ccy: str,
    site_names: dict[UUID, str],
) -> list[CompareInputRow]:
    input_rows: list[CompareInputRow] = []
    for label, reason in _INPUT_LABELS:
        cells: dict[str, CompareInputCell] = {}
        for entry in entries:
            row = entry.line
            reasons = reasons_by_line.get(row.id, ())
            resolved = reason is None or reason not in reasons
            cells[entry.supplier.name] = CompareInputCell(
                value=_input_value(label, row, base_ccy, site_names), resolved=resolved
            )
        input_rows.append(CompareInputRow(label=label, cells=cells))
    return input_rows


async def compare(
    session: AsyncSession,
    *,
    rfq_id: UUID | None = None,
    canonical_item_id: UUID | None = None,
) -> Comparison:
    """Build the comparison screen for one RFQ or one canonical item."""

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("compare requires tenant context")

    item_id, entries = await _resolve_item(
        session, rfq_id=rfq_id, canonical_item_id=canonical_item_id
    )

    settings = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    base_ccy = settings.base_currency if settings is not None else "USD"
    compare_across_sites = settings is not None and settings.compare_across_sites

    as_of = datetime.now(UTC)
    annual_volume = await _annual_volume(session, tenant_id, item_id, as_of)
    baseline_result = await baseline_service.for_item(session, item_id, None, as_of.date())

    if isinstance(baseline_result, NoBaseline):
        no_baseline_rows = [
            _pending_row(entry)
            if entry.line.normalization_status == "pending"
            else _blocked_row(entry)
            for entry in entries
        ]
        return Comparison(
            baseline=None,
            baseline_reason=baseline_result.reason,
            rows=no_baseline_rows,
            best=None,
            best_reason=None,
            inputs=_build_inputs(entries, {}, base_ccy, await _site_names(session, entries)),
            annual_volume=annual_volume,
            currency=base_ccy,
            savings_per_year=None,
        )

    baseline = await _baseline_observation(session, tenant_id, baseline_result.observation_id)
    observation = baseline.observation
    baseline_price = baseline_result.price
    typical_order_quantity = observation.quantity or Decimal("0")
    baseline_candidate = Candidate(
        normalized=NormalizedPrice(
            unit_price_ex_tax=Decimal("0"),
            freight_per_unit=Decimal("0"),
            discount_per_unit=Decimal("0"),
            landed_unit_price=baseline_price,
            currency=base_ccy,
            fx_rate=Decimal("1"),
            fx_rate_date=as_of.date(),
            fx_source="stored",
            assumptions=(),
        ),
        quantity_tier=(Decimal("0"), None),
        incoterm=observation.incoterm,
        site_id=None if observation.site_id is None else str(observation.site_id),
    )
    policy = ComparePolicy(
        typical_order_quantity=typical_order_quantity,
        compare_across_sites=compare_across_sites,
    )
    # The naive/raw view applies no adjustment at all, not even currency
    # conversion: it is what a naive tool would compare directly.
    naive_baseline = observation.quoted_price

    rows: list[CompareRow] = []
    reasons_by_line: dict[UUID, tuple[BlockReason | str, ...]] = {}
    for entry in entries:
        if entry.line.normalization_status == "pending":
            rows.append(_pending_row(entry))
            continue
        row, reasons = _compare_row(
            entry,
            baseline_candidate=baseline_candidate,
            baseline_price=baseline_price,
            naive_baseline=naive_baseline,
            naive_baseline_currency=observation.currency,
            policy=policy,
            base_ccy=base_ccy,
        )
        rows.append(row)
        reasons_by_line[entry.line.id] = reasons

    best = _best(rows, observation.supplier_id, baseline_price)
    best_reason = (
        "no_cheaper_comparable_quote"
        if best is None and _candidates(rows, observation.supplier_id)
        else None
    )
    savings_per_year = _savings_per_year(best, baseline_price, annual_volume, base_ccy)

    return Comparison(
        baseline=CompareBaseline(
            observation_id=baseline_result.observation_id,
            price=baseline_price,
            currency=base_ccy,
            source_type=baseline_result.source,
            source_reference=baseline.source_reference,
            supplier=CompareSupplier(
                id=baseline.supplier.id if baseline.supplier else observation.supplier_id,
                name=baseline.supplier.name if baseline.supplier else "",
            ),
            observed_at=baseline_result.observed_at,
            quantity=observation.quantity,
        ),
        baseline_reason=None,
        rows=rows,
        best=best,
        best_reason=best_reason,
        inputs=_build_inputs(
            entries, reasons_by_line, base_ccy, await _site_names(session, entries)
        ),
        annual_volume=annual_volume,
        currency=base_ccy,
        savings_per_year=savings_per_year,
    )


def _blocked_row(entry: _Entry) -> CompareRow:
    """A row with no baseline to compare against at all: refuse, don't guess."""

    row = entry.line
    return CompareRow(
        supplier=CompareSupplier(id=entry.supplier.id, name=entry.supplier.name),
        quote_reference=entry.reference,
        raw=_raw_quote(row),
        naive_number=row.quoted_price,
        naive_saving=Decimal("0"),
        normalized=None,
        blocked_reasons=["baseline_unavailable"],
        confidence=Confidence.UNVERIFIED.value,
        assumptions=[],
        delta_pct=None,
        status="blocked",
    )


__all__ = ["compare"]
