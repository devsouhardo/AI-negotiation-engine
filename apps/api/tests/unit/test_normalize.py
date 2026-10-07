"""Tests for pure landed-cost normalization."""

from datetime import date
from decimal import Decimal

import pytest
from app.rules.fx import Converted, FxUnavailable
from app.rules.normalize import normalize
from app.rules.types import Assumption, LineInput, NormalizedPrice, PackInput, Unresolved
from hypothesis import given
from hypothesis import strategies as st

_DATE = date(2026, 9, 14)


def _fx_identity(amount: Decimal, from_ccy: str, to_ccy: str, on_date: date) -> Converted:
    del on_date
    return Converted(
        amount=amount,
        rate=Decimal("1"),
        source="identity" if from_ccy == to_ccy else "ecb",
        rate_date=_DATE,
    )


def _fx_eur(amount: Decimal, from_ccy: str, to_ccy: str, on_date: date) -> Converted:
    del on_date
    if from_ccy == "EUR" and to_ccy == "USD":
        return Converted(
            amount=amount * Decimal("1.10"),
            rate=Decimal("1.10"),
            source="ecb",
            rate_date=_DATE,
        )
    return Converted(amount=amount, rate=Decimal("1"), source="identity", rate_date=_DATE)


def _fx_unavailable(amount: Decimal, from_ccy: str, to_ccy: str, on_date: date) -> Converted:
    del amount
    raise FxUnavailable(from_ccy, to_ccy, on_date)


def _line(**overrides: object) -> LineInput:
    values: dict[str, object] = {
        "quoted_price": Decimal("1.00"),
        "quoted_unit": "each",
        "base_unit": "each",
        "currency": "USD",
        "effective_date": _DATE,
        "quantity": Decimal("1000"),
        "tax_included": False,
    }
    values.update(overrides)
    return LineInput(**values)  # type: ignore[arg-type]


def _confirmed(units: str = "1") -> PackInput:
    return PackInput(units_per_pack=Decimal(units), confirmed=True)


def test_apex_box_of_100_gives_0_480() -> None:
    line = _line(quoted_price=Decimal("48.00"), quoted_unit="box", base_unit="each")

    result = normalize(line, _confirmed("100"), _fx_identity, "USD")

    assert isinstance(result, NormalizedPrice)
    assert result.unit_price_ex_tax == Decimal("0.480000")
    assert result.freight_per_unit == Decimal("0.000000")
    assert result.discount_per_unit == Decimal("0.000000")
    assert result.landed_unit_price == Decimal("0.480000")


def test_meridian_inc_vat_exw_freight_gives_0_488333() -> None:
    line = _line(
        quoted_price=Decimal("0.55"),
        tax_included=True,
        tax_rate=Decimal("0.20"),
        freight_amount=Decimal("30.00"),
        incoterm="EXW",
    )

    result = normalize(line, None, _fx_identity, "USD")

    assert isinstance(result, NormalizedPrice)
    assert result.unit_price_ex_tax == Decimal("0.458333")
    assert result.freight_per_unit == Decimal("0.030000")
    assert result.landed_unit_price == Decimal("0.488333")


@pytest.mark.gate
def test_crestline_unconfirmed_pack_unresolved() -> None:
    line = _line(quoted_price=Decimal("470.00"), quoted_unit="case", base_unit="each")

    result = normalize(
        line,
        PackInput(units_per_pack=Decimal("100"), confirmed=False),
        _fx_identity,
        "USD",
    )

    assert result == Unresolved(reasons=("pack_unconfirmed",))


def test_tax_unknown_unresolved() -> None:
    result = normalize(_line(tax_included=None), _confirmed(), _fx_identity, "USD")

    assert result == Unresolved(reasons=("tax_unknown",))


def test_eur_quote_converted_with_fx_rate_recorded() -> None:
    line = _line(quoted_price=Decimal("2.00"), currency="EUR")

    result = normalize(line, _confirmed(), _fx_eur, "USD")

    assert isinstance(result, NormalizedPrice)
    assert result.currency == "USD"
    assert result.unit_price_ex_tax == Decimal("2.200000")
    assert result.fx_rate == Decimal("1.100000")
    assert result.fx_rate_date == _DATE
    assert result.fx_source == "ecb"


def test_fx_unavailable_unresolved() -> None:
    result = normalize(_line(currency="EUR"), _confirmed(), _fx_unavailable, "USD")

    assert result == Unresolved(reasons=("fx_unavailable",))


def test_percent_discount_applied_after_tax_removal() -> None:
    line = _line(
        quoted_price=Decimal("1.20"),
        tax_included=True,
        tax_rate=Decimal("0.20"),
        discount_pct=Decimal("0.10"),
    )

    result = normalize(line, _confirmed(), _fx_identity, "USD")

    assert isinstance(result, NormalizedPrice)
    assert result.unit_price_ex_tax == Decimal("1.000000")
    assert result.discount_per_unit == Decimal("0.100000")
    assert result.landed_unit_price == Decimal("0.900000")


def test_multiple_reasons_collected() -> None:
    line = _line(
        quoted_unit="box",
        base_unit="each",
        tax_included=None,
        quantity=None,
        freight_amount=Decimal("3"),
        discount_amount=Decimal("1"),
        discount_pct=Decimal("0.1"),
        currency="EUR",
    )

    result = normalize(line, None, _fx_unavailable, "USD")

    assert isinstance(result, Unresolved)
    assert result.reasons == (
        "pack_unconfirmed",
        "tax_unknown",
        "quantity_missing_for_freight",
        "discount_ambiguous",
        "fx_unavailable",
    )


def test_discount_amount_without_quantity_unresolved() -> None:
    line = _line(quantity=None, discount_amount=Decimal("1"))

    result = normalize(line, _confirmed(), _fx_identity, "USD")

    assert isinstance(result, Unresolved)
    assert result.reasons == ("quantity_missing_for_discount",)


def test_exw_without_freight_adds_assumption() -> None:
    result = normalize(_line(incoterm="EXW"), _confirmed(), _fx_identity, "USD")

    assert isinstance(result, NormalizedPrice)
    assert result.assumptions == (
        Assumption(
            code="freight_unknown_exw",
            detail="No freight amount was provided for an EXW/FCA quote.",
        ),
    )


@pytest.mark.gate
@given(
    price=st.decimals(
        min_value="0.01",
        max_value="100000",
        places=2,
        allow_nan=False,
        allow_infinity=False,
    ),
    units=st.integers(min_value=1, max_value=1000),
)
def test_property_scaling_price_and_pack_together_is_invariant(price: Decimal, units: int) -> None:
    multiplier = Decimal(units)
    first = normalize(
        _line(quoted_price=price, quoted_unit="box", base_unit="each"),
        _confirmed(str(units)),
        _fx_identity,
        "USD",
    )
    second = normalize(
        _line(quoted_price=price * multiplier, quoted_unit="box", base_unit="each"),
        _confirmed(str(units * units)),
        _fx_identity,
        "USD",
    )

    assert isinstance(first, NormalizedPrice)
    assert isinstance(second, NormalizedPrice)
    assert first.unit_price_ex_tax == second.unit_price_ex_tax


@pytest.mark.gate
@given(
    price=st.decimals(
        min_value="0.01",
        max_value="100000",
        places=2,
        allow_nan=False,
        allow_infinity=False,
    )
)
def test_property_all_outputs_decimal(price: Decimal) -> None:
    result = normalize(_line(quoted_price=price), _confirmed(), _fx_identity, "USD")

    assert isinstance(result, NormalizedPrice)
    assert all(
        isinstance(value, Decimal)
        for value in (
            result.unit_price_ex_tax,
            result.freight_per_unit,
            result.discount_per_unit,
            result.landed_unit_price,
            result.fx_rate,
        )
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"quoted_price": Decimal("-1.00")},
        {"quoted_price": Decimal("0")},
        # A discount larger than the price lands below zero.
        {"quoted_price": Decimal("1.00"), "discount_amount": Decimal("2000")},
    ],
    ids=["negative", "zero", "discount_exceeds_price"],
)
def test_non_positive_price_is_unresolved(overrides: dict[str, object]) -> None:
    result = normalize(_line(**overrides), None, _fx_identity, "USD")

    assert isinstance(result, Unresolved)
    assert "non_positive_price" in result.reasons


@pytest.mark.parametrize(
    ("incoterm", "freight_per_unit"),
    [
        ("EXW", Decimal("0.030000")),
        ("FCA", Decimal("0.030000")),
        ("FAS", Decimal("0.030000")),
        ("FOB", Decimal("0.030000")),
        (None, Decimal("0.030000")),
        ("CPT", Decimal("0")),
        ("CIP", Decimal("0")),
        ("CFR", Decimal("0")),
        ("CIF", Decimal("0")),
        ("DAP", Decimal("0")),
        ("DPU", Decimal("0")),
        ("DDP", Decimal("0")),
        ("dap", Decimal("0")),
    ],
)
def test_freight_added_only_when_the_incoterm_leaves_carriage_to_the_buyer(
    incoterm: str | None, freight_per_unit: Decimal
) -> None:
    line = _line(freight_amount=Decimal("30.00"), incoterm=incoterm)

    result = normalize(line, None, _fx_identity, "USD")

    assert isinstance(result, NormalizedPrice)
    assert result.freight_per_unit == freight_per_unit
    assert result.landed_unit_price == Decimal("1.00") + freight_per_unit
