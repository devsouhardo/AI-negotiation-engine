"""Deterministic savings math: identified, agreed and realized, plus volume basis.

The only place a savings amount is computed. Every stage shares one delta:
``max(0, baseline - price) * quantity``, at full precision, quantized once
at the end. This module never reads the database and never returns a
negative saving; a price above baseline is simply zero.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Literal

MINOR_UNITS: Mapping[str, int] = {
    "USD": 2,
    "EUR": 2,
    "GBP": 2,
    "SEK": 2,
    "JPY": 0,
    "KWD": 3,
    "BHD": 3,
}


def quantize(amount: Decimal, currency: str) -> Decimal:
    """Round to the currency's minor unit, half to even."""

    exponent = Decimal(1).scaleb(-MINOR_UNITS.get(currency, 2))
    return amount.quantize(exponent, rounding=ROUND_HALF_EVEN)


def _delta_times_qty(baseline: Decimal, price: Decimal, qty: Decimal, currency: str) -> Decimal:
    if baseline < 0 or price < 0 or qty < 0:
        raise ValueError("baseline, price and quantity must not be negative")
    delta = max(Decimal(0), baseline - price)
    return quantize(delta * qty, currency)


def identified(
    baseline_price: Decimal, alternative_price: Decimal, annual_volume: Decimal, currency: str
) -> Decimal:
    """Savings from switching to a cheaper alternative at the annual volume."""

    return _delta_times_qty(baseline_price, alternative_price, annual_volume, currency)


def agreed(
    baseline_price: Decimal, agreed_price: Decimal, annual_volume: Decimal, currency: str
) -> Decimal:
    """Savings locked in by a negotiated price, at the annual volume."""

    return _delta_times_qty(baseline_price, agreed_price, annual_volume, currency)


def realized(
    baseline_price: Decimal, realized_price: Decimal, quantity_invoiced: Decimal, currency: str
) -> Decimal:
    """Savings actually billed, at the quantity invoiced, not the annual volume."""

    return _delta_times_qty(baseline_price, realized_price, quantity_invoiced, currency)


def pct_of(amount: Decimal, pct: Decimal, currency: str) -> Decimal:
    """``amount`` scaled by a percentage, quantized to the currency's minor unit."""

    return quantize(amount * pct / Decimal(100), currency)


def format_money(amount: Decimal, currency: str) -> str:
    """Render a quantized amount with thousands separators, for ``calc_text`` prose."""

    minor_units = MINOR_UNITS.get(currency, 2)
    return f"{quantize(amount, currency):,.{minor_units}f}"


def format_quantity(quantity: Decimal) -> str:
    """Render a quantity without insignificant storage-scale zeroes."""

    rendered = format(quantity, ",f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered


@dataclass(frozen=True, slots=True)
class Volume:
    """The annual volume basis chosen for a comparison."""

    quantity: Decimal
    basis: Literal["trailing_12m_invoice", "trailing_12m_po", "declared"]
    assumption: str | None = None


def annual_volume(
    *,
    invoice_quantities: Sequence[tuple[date, Decimal]],
    po_quantities: Sequence[tuple[date, Decimal]],
    declared: Decimal | None,
    as_of: date,
) -> Volume | None:
    """Trailing 12-month invoice quantities, else PO, else declared, else nothing.

    The window is ``(as_of - 365 days, as_of]``. Sources are never mixed.
    """

    window_start = as_of - timedelta(days=365)

    def _sum_in_window(quantities: Sequence[tuple[date, Decimal]]) -> Decimal:
        return sum(
            (qty for observed_at, qty in quantities if window_start < observed_at <= as_of),
            Decimal(0),
        )

    invoice_total = _sum_in_window(invoice_quantities)
    if any(window_start < observed_at <= as_of for observed_at, _ in invoice_quantities):
        return Volume(quantity=invoice_total, basis="trailing_12m_invoice")

    po_total = _sum_in_window(po_quantities)
    if any(window_start < observed_at <= as_of for observed_at, _ in po_quantities):
        return Volume(quantity=po_total, basis="trailing_12m_po")

    if declared is not None:
        return Volume(
            quantity=declared, basis="declared", assumption="volume_declared_not_observed"
        )

    return None


__all__ = [
    "MINOR_UNITS",
    "Volume",
    "agreed",
    "annual_volume",
    "format_money",
    "format_quantity",
    "identified",
    "pct_of",
    "quantize",
    "realized",
]
