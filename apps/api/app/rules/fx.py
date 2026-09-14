"""Pure, deterministic currency conversion rules."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

_EUR = "EUR"
_ONE = Decimal("1")
_EIGHT_PLACES = Decimal("0.00000001")

type Source = Literal["ecb", "override", "identity"]


@dataclass(frozen=True, slots=True)
class RatePoint:
    """A lookup result and the date on which it became effective."""

    rate: Decimal
    rate_date: date


type LookupValue = object
type RateLookup = Callable[[str, date], LookupValue]
type OverrideLookup = Callable[[str, date], LookupValue]


@dataclass(frozen=True, slots=True)
class Converted:
    """The deterministic result of converting one amount."""

    amount: Decimal
    rate: Decimal
    source: Source
    rate_date: date


class FxUnavailable(ValueError):  # noqa: N818 -- public name is the rules contract
    """Raised when neither an ECB rate nor a valid tenant override exists."""

    def __init__(self, from_ccy: str, to_ccy: str, on_date: date) -> None:
        self.from_ccy = from_ccy
        self.to_ccy = to_ccy
        self.on_date = on_date
        super().__init__(f"FX unavailable for {from_ccy}/{to_ccy} on {on_date.isoformat()}")


def _as_point(value: LookupValue, requested_date: date) -> RatePoint | None:
    if value is None:
        return None
    if isinstance(value, RatePoint):
        point = value
    elif isinstance(value, Decimal):
        point = RatePoint(rate=value, rate_date=requested_date)
    elif isinstance(value, tuple) and len(value) == 2:  # noqa: PLR2004
        rate, rate_date = value
        if not isinstance(rate, Decimal) or not isinstance(rate_date, date):
            return None
        point = RatePoint(rate=rate, rate_date=rate_date)
    else:
        # A service may pass a model-shaped object without making the pure
        # rules module import its ORM model.  The normal callable contract
        # remains the typed values above.
        raw_rate = getattr(value, "rate", None)
        raw_date = getattr(value, "rate_date", requested_date)
        if not isinstance(raw_rate, Decimal) or not isinstance(raw_date, date):
            return None
        point = RatePoint(rate=raw_rate, rate_date=raw_date)
    if not point.rate.is_finite() or point.rate <= 0:
        return None
    return point


def _ecb_point(currency: str, on_date: date, lookup: RateLookup) -> RatePoint | None:
    for days_ago in range(8):
        candidate = on_date - timedelta(days=days_ago)
        point = _as_point(lookup(currency, candidate), candidate)
        if point is None:
            continue
        if point.rate_date > on_date or on_date - point.rate_date > timedelta(days=7):
            continue
        return point
    return None


def _override_point(currency: str, on_date: date, lookup: OverrideLookup) -> RatePoint | None:
    point = _as_point(lookup(currency, on_date), on_date)
    if point is None or point.rate_date > on_date:
        return None
    return point


def _resolve(
    currency: str,
    on_date: date,
    rates: RateLookup,
    overrides: OverrideLookup,
) -> tuple[RatePoint, Literal["ecb", "override"]]:
    if currency == _EUR:
        return RatePoint(rate=_ONE, rate_date=on_date), "ecb"
    ecb = _ecb_point(currency, on_date, rates)
    if ecb is not None:
        return ecb, "ecb"
    override = _override_point(currency, on_date, overrides)
    if override is not None:
        return override, "override"
    raise FxUnavailable(currency, _EUR, on_date)


def convert(  # noqa: PLR0913, PLR0917 -- public conversion contract
    amount: Decimal,
    from_ccy: str,
    to_ccy: str,
    on_date: date,
    rates: RateLookup,
    overrides: OverrideLookup,
) -> Converted:
    """Convert ``amount`` through EUR, using only exact deterministic inputs."""

    if not isinstance(amount, Decimal):
        raise TypeError("amount must be a Decimal")
    from_currency = from_ccy.upper()
    to_currency = to_ccy.upper()
    if from_currency == to_currency:
        return Converted(amount=amount, rate=_ONE, source="identity", rate_date=on_date)

    try:
        from_point, from_source = _resolve(from_currency, on_date, rates, overrides)
        to_point, to_source = _resolve(to_currency, on_date, rates, overrides)
    except FxUnavailable as exc:
        raise FxUnavailable(from_currency, to_currency, on_date) from exc

    # Both ECB rates and manual rates are represented as units of their
    # currency per common base unit, so the ratio triangulates through EUR.
    conversion_rate = to_point.rate / from_point.rate
    converted_amount = amount / from_point.rate * to_point.rate
    source: Source = "override" if "override" in (from_source, to_source) else "ecb"
    return Converted(
        amount=converted_amount.quantize(_EIGHT_PLACES),
        rate=conversion_rate.quantize(_EIGHT_PLACES),
        source=source,
        rate_date=min(from_point.rate_date, to_point.rate_date),
    )


__all__ = [
    "Converted",
    "FxUnavailable",
    "OverrideLookup",
    "RateLookup",
    "RatePoint",
    "convert",
]
