"""Display values for screens, digests and drafted emails, quantized here so the
number a person reads is the number the rules produced (#620).

Money is shown at its currency's minor unit, unit prices at ``PRICE_PLACES``
(the comparison's scale and the mock's), quantities without
storage-scale zeroes, and ratios as a percent. The web formatter only groups
digits and adds suffixes; it never rounds.
"""

from decimal import ROUND_HALF_EVEN, Decimal

from app.rules.savings import format_money, format_quantity

PRICE_PLACES = 3
_PRICE_STEP = Decimal(1).scaleb(-PRICE_PLACES)
_PERCENT_STEP = Decimal("0.01")


def money(amount: Decimal, currency: str) -> str:
    """``5,432.04 USD``: grouped, at the currency's minor unit."""

    return f"{format_money(amount, currency)} {currency}"


def price_value(value: Decimal, rounding: str = ROUND_HALF_EVEN) -> Decimal:
    """A unit price rounded to the price scale, untouched when it already fits.

    A floor rounds up (``ROUND_CEILING``) so a target at the shown floor passes.
    """

    rounded = value.quantize(_PRICE_STEP, rounding=rounding)
    return value if rounded == value else rounded


def price(value: Decimal) -> str:
    """``0.520``, ``0.488``: a unit price at the price scale, grouped."""

    return f"{value.quantize(_PRICE_STEP, rounding=ROUND_HALF_EVEN):,f}"


def quantity(value: Decimal) -> str:
    """``9,600``: grouped, without storage-scale zeroes."""

    return format_quantity(value)


def percent(ratio: Decimal) -> str:
    """``3%`` for a ratio of ``0.03``, at most two places."""

    return f"{format_quantity((ratio * 100).quantize(_PERCENT_STEP, rounding=ROUND_HALF_EVEN))}%"


__all__ = ["PRICE_PLACES", "money", "percent", "price", "price_value", "quantity"]
