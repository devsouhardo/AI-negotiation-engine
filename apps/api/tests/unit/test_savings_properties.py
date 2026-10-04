"""Hypothesis property tests for identified savings: zero, non-negative, monotonic, quantized."""

from decimal import Decimal

import pytest
from app.rules.savings import identified, quantize
from hypothesis import given
from hypothesis import strategies as st

_price = st.decimals(
    min_value=Decimal("0"),
    max_value=Decimal("1000"),
    places=6,
    allow_nan=False,
    allow_infinity=False,
)
_volume = st.decimals(
    min_value=Decimal("0"),
    max_value=Decimal("1000000"),
    places=6,
    allow_nan=False,
    allow_infinity=False,
)
_currency = st.sampled_from(["USD", "EUR", "JPY", "KWD"])


@given(price=_price, volume=_volume, currency=_currency)
def test_property_zero_when_equal(price: Decimal, volume: Decimal, currency: str) -> None:
    assert identified(price, price, volume, currency) == Decimal(0)


@pytest.mark.gate
@given(baseline=_price, alternative=_price, volume=_volume, currency=_currency)
def test_property_never_negative(
    baseline: Decimal, alternative: Decimal, volume: Decimal, currency: str
) -> None:
    assert identified(baseline, alternative, volume, currency) >= Decimal(0)


@given(
    baseline=_price,
    lower_alternative=_price,
    delta=st.decimals(min_value=Decimal("0"), max_value=Decimal("1000"), places=6, allow_nan=False),
    volume=_volume,
    currency=_currency,
)
def test_property_monotonic_decreasing_in_alternative(
    baseline: Decimal,
    lower_alternative: Decimal,
    delta: Decimal,
    volume: Decimal,
    currency: str,
) -> None:
    higher_alternative = lower_alternative + delta
    lower_savings = identified(baseline, lower_alternative, volume, currency)
    higher_savings = identified(baseline, higher_alternative, volume, currency)
    assert lower_savings >= higher_savings


@given(
    baseline=_price,
    alternative=_price,
    smaller_volume=_volume,
    volume_delta=st.decimals(
        min_value=Decimal("0"), max_value=Decimal("1000000"), places=6, allow_nan=False
    ),
    currency=_currency,
)
def test_property_monotonic_in_volume(
    baseline: Decimal,
    alternative: Decimal,
    smaller_volume: Decimal,
    volume_delta: Decimal,
    currency: str,
) -> None:
    larger_volume = smaller_volume + volume_delta
    smaller_result = identified(baseline, alternative, smaller_volume, currency)
    larger_result = identified(baseline, alternative, larger_volume, currency)
    assert smaller_result <= larger_result


@pytest.mark.gate
@given(baseline=_price, alternative=_price, volume=_volume, currency=_currency)
def test_property_result_is_quantized_to_minor_unit(
    baseline: Decimal, alternative: Decimal, volume: Decimal, currency: str
) -> None:
    result = identified(baseline, alternative, volume, currency)
    assert result == quantize(result, currency)


@given(
    baseline=_price,
    alternative=_price,
    volume=st.decimals(
        min_value=Decimal("0"), max_value=Decimal("500000"), places=6, allow_nan=False
    ),
    currency=_currency,
)
def test_property_scaling_volume_within_one_minor_unit(
    baseline: Decimal, alternative: Decimal, volume: Decimal, currency: str
) -> None:
    from app.rules.savings import MINOR_UNITS  # noqa: PLC0415 -- keep the table access local

    single = identified(baseline, alternative, volume, currency)
    doubled = identified(baseline, alternative, volume * 2, currency)
    minor_unit_step = Decimal(1).scaleb(-MINOR_UNITS.get(currency, 2))
    assert abs(doubled - 2 * single) <= minor_unit_step
