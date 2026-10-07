"""Display values the rules produce for screens, digests and drafted emails (#620)."""

from decimal import ROUND_CEILING, Decimal

import pytest
from app.rules.display import money, percent, price, price_value, quantity


@pytest.mark.parametrize(
    ("amount", "currency", "shown"),
    [
        (Decimal("5432.040000"), "USD", "5,432.04 USD"),
        (Decimal("1632"), "USD", "1,632.00 USD"),
        (Decimal("0"), "USD", "0.00 USD"),
        (Decimal("120000.5"), "JPY", "120,000 JPY"),
        (Decimal("1.2346"), "KWD", "1.235 KWD"),
        (Decimal("-3.5"), "EUR", "-3.50 EUR"),
    ],
)
def test_money_uses_the_currency_minor_unit(amount: Decimal, currency: str, shown: str) -> None:
    assert money(amount, currency) == shown


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (Decimal("0.520000"), "0.520"),
        (Decimal("0.455000"), "0.455"),
        (Decimal("0.488333"), "0.488"),
        (Decimal("0.42973304"), "0.430"),
        (Decimal("48.000000"), "48.000"),
        (Decimal("56736.75"), "56,736.750"),
        (Decimal("1.0005"), "1.000"),
    ],
)
def test_price_is_at_the_price_scale(value: Decimal, shown: str) -> None:
    assert price(value) == shown


def test_price_value_rounds_only_past_the_price_scale() -> None:
    assert str(price_value(Decimal("0.520000"))) == "0.520000"
    assert str(price_value(Decimal("0.488333"))) == "0.488"
    assert str(price_value(Decimal("0.42973304"))) == "0.430"
    assert str(price_value(Decimal("0.42944"), rounding=ROUND_CEILING)) == "0.430"


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (Decimal("9600.000000"), "9,600"),
        (Decimal("120000.000000"), "120,000"),
        (Decimal("2.500000"), "2.5"),
        (Decimal("100"), "100"),
    ],
)
def test_quantity_drops_storage_zeroes(value: Decimal, shown: str) -> None:
    assert quantity(value) == shown


@pytest.mark.parametrize(
    ("ratio", "shown"),
    [
        (Decimal("0.03"), "3%"),
        (Decimal("0.2000"), "20%"),
        (Decimal("0.068"), "6.8%"),
        (Decimal("0.123456"), "12.35%"),
        (Decimal("0"), "0%"),
    ],
)
def test_percent_shows_a_ratio_as_percent(ratio: Decimal, shown: str) -> None:
    assert percent(ratio) == shown
