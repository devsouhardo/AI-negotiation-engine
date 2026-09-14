"""Pure FX conversion rules tests."""

from collections.abc import Callable
from datetime import date
from decimal import Decimal

import pytest
from app.rules.fx import FxUnavailable, convert
from hypothesis import given
from hypothesis import strategies as st

_ON_DATE = date(2026, 9, 14)


def _rates(values: dict[tuple[str, date], Decimal]) -> Callable[[str, date], Decimal | None]:
    def lookup(currency: str, on_date: date) -> Decimal | None:
        return values.get((currency, on_date))

    return lookup


def _no_overrides(currency: str, on_date: date) -> Decimal | None:
    del currency, on_date
    return None


def test_identity() -> None:
    result = convert(Decimal("12.34000000"), "USD", "USD", _ON_DATE, _rates({}), _no_overrides)

    assert result.amount == Decimal("12.34000000")
    assert result.rate == Decimal("1")
    assert result.source == "identity"
    assert result.rate_date == _ON_DATE


def test_triangulation_usd_to_gbp_via_eur() -> None:
    rates = _rates({("USD", _ON_DATE): Decimal("1.10"), ("GBP", _ON_DATE): Decimal("0.85")})

    result = convert(Decimal("110"), "USD", "GBP", _ON_DATE, rates, _no_overrides)

    assert result.amount == Decimal("85.00000000")
    assert result.rate == Decimal("0.77272727")
    assert result.source == "ecb"
    assert result.rate_date == _ON_DATE


def test_weekend_uses_previous_business_day() -> None:
    friday = date(2026, 9, 11)
    rates = _rates({("USD", friday): Decimal("1.10"), ("GBP", friday): Decimal("0.85")})

    result = convert(Decimal("110"), "USD", "GBP", date(2026, 9, 13), rates, _no_overrides)

    assert result.amount == Decimal("85.00000000")
    assert result.rate_date == friday


def test_gap_beyond_7_days_uses_override_or_raises() -> None:
    rates = _rates({("USD", _ON_DATE): Decimal("1.10")})

    def override(currency: str, on_date: date) -> Decimal | None:
        del on_date
        return Decimal("0.80") if currency == "GBP" else None

    result = convert(Decimal("110"), "USD", "GBP", _ON_DATE, rates, override)
    assert result.amount == Decimal("80.00000000")
    assert result.source == "override"

    with pytest.raises(FxUnavailable):
        convert(Decimal("110"), "USD", "JPY", _ON_DATE, rates, override)


def test_override_wins_only_when_ecb_missing() -> None:
    rates = _rates({("USD", _ON_DATE): Decimal("1.10"), ("GBP", _ON_DATE): Decimal("0.85")})

    def override(currency: str, on_date: date) -> Decimal | None:
        del on_date
        return Decimal("0.80") if currency == "GBP" else None

    ecb_result = convert(Decimal("110"), "USD", "GBP", _ON_DATE, rates, override)
    assert ecb_result.amount == Decimal("85.00000000")
    assert ecb_result.source == "ecb"

    missing_ecb = _rates({("USD", _ON_DATE): Decimal("1.10")})
    override_result = convert(Decimal("110"), "USD", "GBP", _ON_DATE, missing_ecb, override)
    assert override_result.amount == Decimal("80.00000000")
    assert override_result.source == "override"


@given(
    amount=st.decimals(
        min_value=Decimal("0.01"),
        max_value=Decimal("1000000000"),
        places=2,
        allow_nan=False,
        allow_infinity=False,
    ),
    from_currency=st.sampled_from(("USD", "GBP")),
    to_currency=st.sampled_from(("USD", "GBP")),
)
def test_roundtrip_property(amount: Decimal, from_currency: str, to_currency: str) -> None:
    rates = _rates({("USD", _ON_DATE): Decimal("1.10"), ("GBP", _ON_DATE): Decimal("0.85")})

    converted = convert(amount, from_currency, to_currency, _ON_DATE, rates, _no_overrides)
    roundtripped = convert(
        converted.amount,
        to_currency,
        from_currency,
        _ON_DATE,
        rates,
        _no_overrides,
    )

    assert abs(roundtripped.amount - amount) <= Decimal("0.00000001")
