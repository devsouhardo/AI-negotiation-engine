"""Persist deterministic normalization results for ledger price rows."""

from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from typing import cast
from uuid import UUID

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.jobs.queue import enqueue, rerun_key
from app.models.enums import LineType
from app.models.fx import FxOverride, FxRate
from app.models.item import CanonicalItem, ItemPack
from app.models.job import Job
from app.models.price_observation import PriceObservation
from app.models.quote import QuoteLine, SupplierQuote
from app.rules.fx import Converted, RatePoint, convert
from app.rules.normalize import FxFn, normalize
from app.rules.types import LineInput, NormalizedPrice, PackInput, Unresolved


async def _line_input(
    session: AsyncSession,
    row: PriceObservation | QuoteLine,
) -> tuple[LineInput, PackInput | None, UUID | None]:
    """Build pure-rule inputs from one persisted observation or quote line."""

    item_id = row.canonical_item_id
    if item_id is None:
        raise ValueError(f"row {row.id} has no canonical item")
    item = await session.get(CanonicalItem, item_id)
    if item is None:
        raise ValueError(f"canonical item {item_id} is missing")

    pack: PackInput | None = None
    if row.item_pack_id is not None:
        item_pack = await session.get(ItemPack, row.item_pack_id)
        if item_pack is not None:
            pack = PackInput(
                units_per_pack=item_pack.units_per_pack,
                confirmed=item_pack.confirmed,
            )

    effective_date: date | None
    if isinstance(row, PriceObservation):
        effective_date = row.observed_at.date()
        discount_amount = None
        discount_pct = None
    else:
        effective_date = row.effective_date
        if effective_date is None:
            quote = await session.get(SupplierQuote, row.supplier_quote_id)
            effective_date = None if quote is None else quote.quoted_at
        if effective_date is None:
            raise ValueError(f"quote line {row.id} has no effective date")
        discount_amount = row.discount_amount
        discount_pct = row.discount_pct

    line = LineInput(
        quoted_price=row.quoted_price,
        quoted_unit=row.quoted_unit,
        base_unit=item.base_unit,
        currency=row.currency,
        effective_date=effective_date,
        quantity=row.quantity,
        tax_included=row.tax_included,
        tax_rate=row.tax_rate,
        freight_amount=row.freight_amount,
        discount_amount=discount_amount,
        discount_pct=discount_pct,
        incoterm=row.incoterm,
    )
    return line, pack, item_id


def _assumption_dicts(result: NormalizedPrice) -> list[dict[str, str]]:
    return [
        {"code": assumption.code, "detail": assumption.detail} for assumption in result.assumptions
    ]


def _write_detail(row: PriceObservation | QuoteLine) -> None:
    """Keep the legacy detail field useful while dedicated fields stay canonical."""

    row.normalization_detail = {
        "assumptions": row.assumptions,
        "unresolved_reasons": row.unresolved_reasons,
        "confidence": row.confidence,
        "stale": row.stale,
    }


async def normalize_row(
    session: AsyncSession,
    row: PriceObservation | QuoteLine,
    fx: FxFn,
    base_ccy: str,
) -> NormalizedPrice | Unresolved:
    """Normalize and persist one observation or quote line using pure rules."""

    if isinstance(row, QuoteLine) and row.line_type != LineType.GOODS.value:
        blocked = Unresolved(reasons=("line_type_not_goods",))
        row.normalized_unit_price = None
        row.normalization_status = "unresolved"
        row.assumptions = []
        row.unresolved_reasons = list(blocked.reasons)
        row.confidence = "unverified"
        row.normalized_at = datetime.now(UTC)
        row.stale = False
        _write_detail(row)
        return blocked

    line, pack, _ = await _line_input(session, row)
    result = normalize(line, pack, fx, base_ccy)
    now = datetime.now(UTC)

    if isinstance(result, NormalizedPrice):
        row.normalized_unit_price = result.landed_unit_price
        row.normalization_status = "normalized"
        row.assumptions = _assumption_dicts(result)
        row.unresolved_reasons = []
        row.confidence = "probable" if result.assumptions else "verified"
        row.normalized_at = now
        row.stale = False
        if isinstance(row, QuoteLine):
            row.unit_price_ex_tax = result.unit_price_ex_tax
            row.freight_per_unit = result.freight_per_unit
            row.discount_per_unit = result.discount_per_unit
            row.fx_rate = result.fx_rate
            row.fx_rate_date = result.fx_rate_date
        _write_detail(row)
        return result

    # A transient missing FX rate must not destroy the last good price.  It is
    # still recorded as a reason so a caller can surface that the value needs
    # a fresh FX snapshot.
    if (
        row.normalization_status == "normalized"
        and row.normalized_unit_price is not None
        and result.reasons == ("fx_unavailable",)
    ):
        row.unresolved_reasons = list(result.reasons)
        row.stale = True
        _write_detail(row)
        return result

    row.normalized_unit_price = None
    row.normalization_status = "unresolved"
    row.assumptions = []
    row.unresolved_reasons = list(result.reasons)
    row.confidence = "unverified"
    row.normalized_at = now
    row.stale = False
    if isinstance(row, QuoteLine):
        row.unit_price_ex_tax = None
        row.freight_per_unit = None
        row.discount_per_unit = None
        row.fx_rate = None
        row.fx_rate_date = None
    _write_detail(row)
    return result


async def fx_for_session(session: AsyncSession, base_ccy: str) -> FxFn:
    """Bind database FX snapshots to the pure ``convert`` callable."""

    rate_rows = (await session.scalars(select(FxRate))).all()
    rates: dict[tuple[str, date], RatePoint] = {
        (row.quote, row.rate_date): RatePoint(rate=row.rate, rate_date=row.rate_date)
        for row in rate_rows
    }
    override_rows = (await session.scalars(select(FxOverride))).all()
    overrides: dict[str, list[RatePoint]] = {}
    for row in override_rows:
        overrides.setdefault(row.currency, []).append(
            RatePoint(rate=row.rate_to_base, rate_date=row.valid_from)
        )
    for points in overrides.values():
        points.sort(key=lambda point: point.rate_date, reverse=True)

    def rate_lookup(currency: str, on_date: date) -> RatePoint | None:
        return rates.get((currency, on_date))

    def override_lookup(currency: str, on_date: date) -> RatePoint | None:
        return next(
            (point for point in overrides.get(currency, []) if point.rate_date <= on_date),
            None,
        )

    def bound_fx(amount: object, from_ccy: str, to_ccy: str, on_date: date) -> Converted:
        if not isinstance(amount, Decimal):
            raise TypeError("amount must be a Decimal")
        from_currency = from_ccy.upper()
        to_currency = to_ccy.upper()
        if from_currency != to_currency:
            if to_currency == base_ccy.upper():
                point = override_lookup(from_currency, on_date)
                if point is not None:
                    return Converted(
                        amount=amount * point.rate,
                        rate=point.rate,
                        source="override",
                        rate_date=point.rate_date,
                    )
            if from_currency == base_ccy.upper():
                point = override_lookup(to_currency, on_date)
                if point is not None:
                    return Converted(
                        amount=amount / point.rate,
                        rate=Decimal("1") / point.rate,
                        source="override",
                        rate_date=point.rate_date,
                    )
        return convert(amount, from_ccy, to_ccy, on_date, rate_lookup, override_lookup)

    return cast("FxFn", bound_fx)


async def _matching_ids(
    session: AsyncSession,
    *,
    canonical_item_id: UUID | None,
    supplier_id: UUID | None,
    currency: str | None,
    pending_only: bool,
) -> list[UUID]:
    """Find all rows represented by an enqueue request for deterministic hashing."""

    # Unmapped CSV observations and quote lines remain pending until the
    # matching workflow supplies a canonical item.  They are not normalizable
    # yet, so a broad trigger must not hand them to a worker that can only
    # apply item-specific rules.
    observation_filters: list[ColumnElement[bool]] = [
        PriceObservation.canonical_item_id.is_not(None)
    ]
    quote_filters: list[ColumnElement[bool]] = [
        QuoteLine.canonical_item_id.is_not(None),
        QuoteLine.line_type == LineType.GOODS.value,
    ]
    if canonical_item_id is not None:
        observation_filters.append(PriceObservation.canonical_item_id == canonical_item_id)
        quote_filters.append(QuoteLine.canonical_item_id == canonical_item_id)
    if supplier_id is not None:
        observation_filters.append(PriceObservation.supplier_id == supplier_id)
        quote_filters.append(SupplierQuote.supplier_id == supplier_id)
    if currency is not None:
        observation_filters.append(PriceObservation.currency == currency)
        quote_filters.append(QuoteLine.currency == currency)
    if pending_only:
        observation_filters.append(PriceObservation.normalization_status == "pending")
        quote_filters.append(QuoteLine.normalization_status == "pending")

    observations = await session.scalars(select(PriceObservation.id).where(*observation_filters))
    quote_lines = await session.scalars(
        select(QuoteLine.id).join(SupplierQuote).where(*quote_filters)
    )
    return sorted([*observations.all(), *quote_lines.all()], key=str)


def _scope_name(
    canonical_item_id: UUID | None,
    supplier_id: UUID | None,
    currency: str | None,
) -> str:
    parts = [
        name
        for name, value in (
            ("canonical_item", canonical_item_id),
            ("supplier", supplier_id),
            ("currency", currency),
        )
        if value is not None
    ]
    return "_".join(parts) if parts else "all_pending"


async def enqueue_renormalize(
    session: AsyncSession,
    *,
    canonical_item_id: UUID | None = None,
    supplier_id: UUID | None = None,
    currency: str | None = None,
) -> Job | None:
    """Enqueue an idempotent normalization run for the requested tenant scope."""

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("enqueue_renormalize requires tenant context")
    normalized_currency = currency.upper() if currency is not None else None
    no_scope = canonical_item_id is None and supplier_id is None and currency is None
    ids = await _matching_ids(
        session,
        canonical_item_id=canonical_item_id,
        supplier_id=supplier_id,
        currency=normalized_currency,
        pending_only=no_scope,
    )
    id_hash = sha256(",".join(str(row_id) for row_id in ids).encode()).hexdigest()
    snapshot_date = datetime.now(UTC).date().isoformat()
    scope = _scope_name(canonical_item_id, supplier_id, normalized_currency)
    # A pack confirmed or a rate overridden after today's run must run again.
    idempotency_key = await rerun_key(session, f"normalize:{scope}:{id_hash}:{snapshot_date}")

    payload: dict[str, object]
    if no_scope:
        payload = {"all_pending": True}
    else:
        payload = {}
        if canonical_item_id is not None:
            payload["canonical_item_id"] = str(canonical_item_id)
        if supplier_id is not None:
            payload["supplier_id"] = str(supplier_id)
        if normalized_currency is not None:
            payload["currency"] = normalized_currency
    return await enqueue(
        session,
        "normalize_observations",
        payload,
        idempotency_key,
        tenant_id=tenant_id,
    )


__all__ = ["enqueue_renormalize", "fx_for_session", "normalize_row"]
