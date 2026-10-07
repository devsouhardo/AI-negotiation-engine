"""A reply's price is landed with the reply's own terms, not the reference quote's (#588)."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

from app.jobs.classify_reply import reply_line
from app.models.quote import QuoteLine
from app.rules.fx import Converted
from app.rules.normalize import normalize
from app.rules.types import NormalizedPrice, Unresolved

_DATE = date(2026, 9, 22)


def _fx_identity(amount: Decimal, from_ccy: str, to_ccy: str, on_date: date) -> Converted:
    del from_ccy, to_ccy, on_date
    return Converted(amount=amount, rate=Decimal("1"), source="identity", rate_date=_DATE)


def _reference() -> QuoteLine:
    """The seeded Meridian glove line: EXW, 20% tax-inclusive, 30 freight on 1,000 units."""

    return QuoteLine.new(
        tenant_id=uuid4(),
        supplier_quote_id=uuid4(),
        line_no=1,
        supplier_description="Nitrile gloves, medium",
        quoted_price=Decimal("0.550"),
        quoted_unit="each",
        currency="USD",
        quantity=Decimal("1000"),
        tax_included=True,
        tax_rate=Decimal("0.20"),
        freight_amount=Decimal("30"),
        discount_pct=Decimal("0.05"),
        incoterm="EXW",
    )


def _land(incoterm: str | None, tax_included: bool | None) -> NormalizedPrice | Unresolved:
    line = reply_line(
        _reference(),
        base_unit="each",
        price=Decimal("0.468"),
        currency="USD",
        effective_date=_DATE,
        incoterm=incoterm,
        tax_included=tax_included,
    )
    return normalize(line, None, _fx_identity, "USD")


def test_dap_reply_does_not_add_reference_freight() -> None:
    result = _land("DAP", tax_included=False)

    assert isinstance(result, NormalizedPrice)
    assert result.freight_per_unit == Decimal("0")
    assert result.landed_unit_price == Decimal("0.468000")


def test_reply_without_tax_treatment_is_unresolved() -> None:
    assert _land("DAP", tax_included=None) == Unresolved(reasons=("tax_unknown",))


def test_tax_inclusive_reply_does_not_borrow_the_reference_rate() -> None:
    assert _land("DAP", tax_included=True) == Unresolved(reasons=("tax_unknown",))


def test_exw_reply_still_adds_reference_freight() -> None:
    result = _land("EXW", tax_included=False)

    assert isinstance(result, NormalizedPrice)
    assert result.freight_per_unit == Decimal("0.030000")
    assert result.landed_unit_price == Decimal("0.498000")


def test_reply_does_not_carry_the_reference_discount() -> None:
    result = _land("EXW", tax_included=False)

    assert isinstance(result, NormalizedPrice)
    assert result.discount_per_unit == Decimal("0")
