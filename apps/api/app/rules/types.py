"""Typed values used by the deterministic price-normalization rules."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class LineInput:
    """The quote facts needed to normalize one goods line."""

    quoted_price: Decimal
    quoted_unit: str
    base_unit: str
    currency: str
    effective_date: date
    quantity: Decimal | None = None
    tax_included: bool | None = None
    tax_rate: Decimal | None = None
    freight_amount: Decimal | None = None
    discount_amount: Decimal | None = None
    discount_pct: Decimal | None = None
    incoterm: str | None = None


@dataclass(frozen=True, slots=True)
class PackInput:
    """A pack relationship and its human-confirmed state."""

    units_per_pack: Decimal | None
    confirmed: bool


@dataclass(frozen=True, slots=True)
class Assumption:
    """A non-blocking assumption made while normalizing a line."""

    code: str
    detail: str


@dataclass(frozen=True, slots=True)
class NormalizedPrice:
    """A comparable landed price in the tenant base currency."""

    unit_price_ex_tax: Decimal
    freight_per_unit: Decimal
    discount_per_unit: Decimal
    landed_unit_price: Decimal
    currency: str
    fx_rate: Decimal
    fx_rate_date: date
    fx_source: str
    assumptions: tuple[Assumption, ...]


@dataclass(frozen=True, slots=True)
class Unresolved:
    """A normalization result blocked by one or more missing facts."""

    reasons: tuple[str, ...]


__all__ = [
    "Assumption",
    "LineInput",
    "NormalizedPrice",
    "PackInput",
    "Unresolved",
]
