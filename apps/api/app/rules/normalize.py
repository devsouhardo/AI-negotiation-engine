"""Pure landed-cost normalization rules."""

from collections.abc import Callable
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

from app.rules.fx import Converted, FxUnavailable
from app.rules.types import Assumption, LineInput, NormalizedPrice, PackInput, Unresolved

_ONE = Decimal("1")
_ZERO = Decimal("0")
_SIX_PLACES = Decimal("0.000001")
# C- and D-terms: the seller pays carriage to the named place, so a freight
# amount on the line is already in the price and is not added again (#588).
DELIVERED_INCOTERMS = frozenset({"DAP", "DDP", "DPU", "CIP", "CPT", "CIF", "CFR"})

# ``convert`` has two lookup dependencies; callers bind those with ``partial``
# (or another bound callable) before passing it to ``normalize``.
type FxFn = Callable[[Decimal, str, str, date], Converted]


def _quantize(value: Decimal) -> Decimal:
    """Round only completed output values to the rules' six-place precision."""

    return value.quantize(_SIX_PLACES, rounding=ROUND_HALF_EVEN)


def _add_reason(reasons: list[str], reason: str) -> None:
    if reason not in reasons:
        reasons.append(reason)


def _units_per_base_unit(
    line: LineInput,
    pack: PackInput | None,
    reasons: list[str],
) -> Decimal | None:
    if line.quoted_unit == line.base_unit:
        return _ONE
    if pack is None or not pack.confirmed or pack.units_per_pack is None:
        _add_reason(reasons, "pack_unconfirmed")
        return None
    return pack.units_per_pack


def _tax_exclusive_price(line: LineInput, reasons: list[str]) -> Decimal | None:
    if line.tax_included is True:
        if line.tax_rate is None:
            _add_reason(reasons, "tax_unknown")
            return None
        return line.quoted_price / (_ONE + line.tax_rate)
    if line.tax_included is False:
        return line.quoted_price
    _add_reason(reasons, "tax_unknown")
    return None


def _freight_per_unit(line: LineInput, reasons: list[str]) -> Decimal:
    if line.freight_amount is None:
        return _ZERO
    if line.incoterm is not None and line.incoterm.upper() in DELIVERED_INCOTERMS:
        return _ZERO
    if line.quantity is None or line.quantity <= _ZERO:
        _add_reason(reasons, "quantity_missing_for_freight")
        return _ZERO
    return line.freight_amount / line.quantity


def _discount_per_unit(
    line: LineInput,
    tax_exclusive_price: Decimal | None,
    reasons: list[str],
) -> Decimal:
    if line.discount_amount is not None and line.discount_pct is not None:
        _add_reason(reasons, "discount_ambiguous")
        return _ZERO
    if line.discount_pct is not None:
        if tax_exclusive_price is None:
            return _ZERO
        return tax_exclusive_price * line.discount_pct
    if line.discount_amount is not None:
        # A line-level amount is spread across the ordered quantity. Without
        # a quantity this cannot be turned into a per-unit figure, so it is
        # unresolved rather than treated as if it applied to one unit
        # (mirrors quantity_missing_for_freight for the same reason).
        if line.quantity is None or line.quantity <= _ZERO:
            _add_reason(reasons, "quantity_missing_for_discount")
            return _ZERO
        return line.discount_amount / line.quantity
    return _ZERO


def normalize(
    line: LineInput,
    pack: PackInput | None,
    fx: FxFn,
    base_ccy: str,
) -> NormalizedPrice | Unresolved:
    """Normalize one quote line into a landed, ex-tax base-unit price."""

    reasons: list[str] = []
    assumptions: list[Assumption] = []

    # A zero or negative goods price (a typo, a credit note read as a quote) would
    # become the best price with a fabricated saving (#622, golden rule 6).
    if line.quoted_price <= _ZERO:
        _add_reason(reasons, "non_positive_price")
    units_per_base_unit = _units_per_base_unit(line, pack, reasons)
    tax_exclusive_quoted_price = _tax_exclusive_price(line, reasons)
    freight_per_unit_quoted = _freight_per_unit(line, reasons)
    discount_per_unit_quoted = _discount_per_unit(line, tax_exclusive_quoted_price, reasons)

    if (
        line.freight_amount is None
        and line.incoterm is not None
        and line.incoterm.upper() in {"EXW", "FCA"}
    ):
        assumptions.append(
            Assumption(
                code="freight_unknown_exw",
                detail="No freight amount was provided for an EXW/FCA quote.",
            )
        )

    if units_per_base_unit is None:
        unit_price_ex_tax_quoted = None
    else:
        unit_price_ex_tax_quoted = (
            tax_exclusive_quoted_price / units_per_base_unit
            if tax_exclusive_quoted_price is not None
            else None
        )

    # Run the injected FX function even when another independent fact is
    # unresolved, so fx_unavailable is collected with all other reasons.
    fx_input = unit_price_ex_tax_quoted
    if fx_input is None:
        fx_input = line.quoted_price
    try:
        converted = fx(fx_input, line.currency, base_ccy, line.effective_date)
    except FxUnavailable:
        _add_reason(reasons, "fx_unavailable")
        converted = None

    if reasons:
        return Unresolved(reasons=tuple(reasons))
    if converted is None or unit_price_ex_tax_quoted is None:
        # The branches above make this unreachable, but this guard keeps the
        # return contract explicit if the implementation gains new blockers.
        return Unresolved(reasons=("fx_unavailable",))

    converted_unit_price = converted.amount
    converted_freight = freight_per_unit_quoted * converted.rate
    converted_discount = discount_per_unit_quoted * converted.rate
    landed = converted_unit_price + converted_freight - converted_discount
    if landed <= _ZERO:
        return Unresolved(reasons=("non_positive_price",))

    return NormalizedPrice(
        unit_price_ex_tax=_quantize(converted_unit_price),
        freight_per_unit=_quantize(converted_freight),
        discount_per_unit=_quantize(converted_discount),
        landed_unit_price=_quantize(landed),
        currency=base_ccy.upper(),
        fx_rate=_quantize(converted.rate),
        fx_rate_date=converted.rate_date,
        fx_source=converted.source,
        assumptions=tuple(assumptions),
    )


__all__ = ["DELIVERED_INCOTERMS", "FxFn", "normalize"]
