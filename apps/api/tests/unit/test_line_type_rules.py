"""Deterministic line-type rules."""

from decimal import Decimal

from app.models.enums import LineType
from app.rules.line_type import classify_by_rules


def test_freight_keywords() -> None:
    for description, amount in (
        ("Freight", "30.00"),
        ("Shipping charge", "30.00"),
        ("Delivery", "12.00"),
        ("Carriage", "8.00"),
        ("Handling fee", "4.00"),
    ):
        assert classify_by_rules(description, Decimal(amount), "goods") is LineType.FREIGHT


def test_discount_with_negative_amount() -> None:
    assert classify_by_rules("Volume discount", Decimal("-12.50"), "goods") is LineType.DISCOUNT
    assert (
        classify_by_rules("5% promotional discount", Decimal("12.50"), "goods") is LineType.DISCOUNT
    )


def test_tax_lines() -> None:
    assert classify_by_rules("VAT", Decimal("2.50"), "goods") is LineType.TAX
    assert classify_by_rules("Sales tax", Decimal("2.50"), "goods") is LineType.TAX
    assert classify_by_rules("GST", Decimal("2.50"), "goods") is LineType.TAX


def test_ambiguous_returns_none() -> None:
    assert classify_by_rules("Nitrile gloves shipping", Decimal("30.00"), "goods") is None
