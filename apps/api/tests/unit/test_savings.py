"""Table tests for deterministic savings calculation: stages, rounding, volume basis."""

from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from app.rules.baseline import Baseline
from app.rules.compare import Comparable
from app.rules.detect_cheaper import QuoteCandidate, detect
from app.rules.savings import (
    Volume,
    agreed,
    annual_volume,
    format_money,
    identified,
    pct_of,
    quantize,
    realized,
)
from app.services.comparison import _savings_per_year

from tests.unit.test_comparison import _row


def test_gloves_identified_3840_00() -> None:
    result = identified(Decimal("0.520"), Decimal("0.488"), Decimal("120000"), "USD")
    assert result == Decimal("3840.00")


def test_corrugated_breach_identified_2150_40() -> None:
    result = identified(Decimal("0.91"), Decimal("0.8652"), Decimal("48000"), "USD")
    assert result == Decimal("2150.40")


def test_agreed_gloves_0_468_is_6240_00() -> None:
    result = agreed(Decimal("0.520"), Decimal("0.468"), Decimal("120000"), "USD")
    assert result == Decimal("6240.00")


def test_realized_uses_invoiced_quantity_not_annual() -> None:
    result = realized(Decimal("0.520"), Decimal("0.468"), Decimal("10000"), "USD")
    assert result == Decimal("520.00")


def test_half_even_rounding_at_minor_unit() -> None:
    assert quantize(Decimal("0.005"), "USD") == Decimal("0.00")
    assert quantize(Decimal("0.015"), "USD") == Decimal("0.02")


def test_jpy_zero_minor_units_and_kwd_three() -> None:
    assert quantize(Decimal("128.6"), "JPY") == Decimal("129")
    assert quantize(Decimal("1.2345"), "KWD") == Decimal("1.234")
    assert quantize(Decimal("1.2355"), "KWD") == Decimal("1.236")


def test_unknown_currency_defaults_to_two() -> None:
    assert quantize(Decimal("1.005"), "ZZZ") == Decimal("1.00")


def test_no_quantize_before_multiply() -> None:
    result = identified(Decimal("0.4875"), Decimal("0.4800"), Decimal("100000"), "USD")
    assert result == Decimal("750.00")
    assert result != Decimal("700.00")
    assert result != Decimal("800.00")


def test_price_above_baseline_returns_zero() -> None:
    result = identified(Decimal("0.488"), Decimal("0.520"), Decimal("120000"), "USD")
    assert result == Decimal("0.00")


def test_negative_input_raises() -> None:
    with pytest.raises(ValueError, match="negative"):
        identified(Decimal("1"), Decimal("-1"), Decimal("10"), "USD")
    with pytest.raises(ValueError, match="negative"):
        identified(Decimal("1"), Decimal("0.5"), Decimal("-10"), "USD")
    with pytest.raises(ValueError, match="negative"):
        identified(Decimal("-1"), Decimal("0.5"), Decimal("10"), "USD")


def test_pct_of_1920() -> None:
    assert pct_of(Decimal("96000"), Decimal("2"), "USD") == Decimal("1920.00")


def test_format_money_thousands_and_minor() -> None:
    assert format_money(Decimal("3840.00"), "USD") == "3,840.00"
    assert format_money(Decimal("1234567"), "JPY") == "1,234,567"


def test_annual_volume_prefers_invoice_then_po_then_declared() -> None:
    as_of = date(2026, 9, 5)
    invoice_result = annual_volume(
        invoice_quantities=[(date(2026, 6, 1), Decimal("120000"))],
        po_quantities=[(date(2026, 6, 1), Decimal("50000"))],
        declared=Decimal("10000"),
        as_of=as_of,
    )
    assert invoice_result == Volume(quantity=Decimal("120000"), basis="trailing_12m_invoice")

    po_result = annual_volume(
        invoice_quantities=[],
        po_quantities=[(date(2026, 6, 1), Decimal("50000"))],
        declared=Decimal("10000"),
        as_of=as_of,
    )
    assert po_result == Volume(quantity=Decimal("50000"), basis="trailing_12m_po")


def test_annual_volume_window_365_days_exclusive_start() -> None:
    as_of = date(2026, 9, 5)
    window_start = date(2025, 9, 5)

    on_boundary_excluded = annual_volume(
        invoice_quantities=[(window_start, Decimal("100"))],
        po_quantities=[],
        declared=None,
        as_of=as_of,
    )
    assert on_boundary_excluded is None

    one_day_after_start_included = annual_volume(
        invoice_quantities=[(date(2025, 9, 6), Decimal("100"))],
        po_quantities=[],
        declared=None,
        as_of=as_of,
    )
    assert one_day_after_start_included == Volume(
        quantity=Decimal("100"), basis="trailing_12m_invoice"
    )

    on_as_of_included = annual_volume(
        invoice_quantities=[(as_of, Decimal("50"))],
        po_quantities=[],
        declared=None,
        as_of=as_of,
    )
    assert on_as_of_included == Volume(quantity=Decimal("50"), basis="trailing_12m_invoice")


def test_annual_volume_declared_sets_assumption() -> None:
    result = annual_volume(
        invoice_quantities=[],
        po_quantities=[],
        declared=Decimal("15000"),
        as_of=date(2026, 9, 5),
    )
    assert result == Volume(
        quantity=Decimal("15000"),
        basis="declared",
        assumption="volume_declared_not_observed",
    )


def test_annual_volume_none_when_nothing() -> None:
    result = annual_volume(
        invoice_quantities=[],
        po_quantities=[],
        declared=None,
        as_of=date(2026, 9, 5),
    )
    assert result is None


def test_compare_and_opportunity_saving_match() -> None:
    """One saving for one quote: full precision, rounded once at the end (#632)."""

    # Meridian: 0.55 incl 20% tax plus 30 freight per 1,000 lands at 0.488333.
    landed = Decimal("0.488333")
    baseline = Baseline(
        observation_id=UUID(int=1),
        price=Decimal("0.520000"),
        source="invoice",
        observed_at=date(2026, 7, 14),
        currency="USD",
        assumptions=(),
    )
    candidate = QuoteCandidate(
        quote_line_id=UUID(int=2),
        supplier_id=UUID(int=3),
        supplier_quote_id=UUID(int=4),
        landed_unit_price=landed,
        currency="USD",
        confidence="verified",
        comparison=Comparable(assumptions=()),
        assumptions=(),
    )
    volume = Decimal("120000")

    opportunity = detect(baseline, [candidate], annual_volume=volume).proposals[0]
    compare = _savings_per_year(_row(str(landed)), baseline.price, volume, "USD")

    assert compare == opportunity.identified_savings == Decimal("3800.04")
