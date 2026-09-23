"""Deterministic post-checks on extracted quote lines (#225)."""

from decimal import Decimal

from app.rules.quote_checks import parse_decimal, post_check, settle
from app.schemas.quote_extraction import (
    ExtractedLine,
    FieldSpan,
    PageText,
    QuoteExtraction,
    SpanRef,
)

PAGE = PageText(
    number=1,
    text=(
        "QUOTATION SQ-2031-B\nMeridian Supplies\nAll prices in USD, inc VAT at 20%.\n"
        "Nitrile gloves, medium   1,000 each   0.55 / each   550.00\n"
        "Freight EXW  30.00\nTerms: Net 30\n"
    ),
)


def _line(**overrides: object) -> ExtractedLine:
    values: dict[str, object] = {
        "description": "Nitrile gloves, medium",
        "quoted_price": "0.55",
        "quoted_unit": "each",
        "quantity": "1,000",
        "line_total": "550.00",
        "currency": "USD",
        "tax_included": "true",
        "tax_rate": "20",
        "confidence": 95,
        "evidence": SpanRef(
            page=1,
            char_start=0,
            char_end=10,
            quoted_text="Nitrile gloves, medium   1,000 each   0.55 / each   550.00",
        ),
        "field_spans": [
            FieldSpan(
                field="tax_rate",
                span=SpanRef(page=1, char_start=0, char_end=5, quoted_text="inc VAT at 20%"),
            )
        ],
    }
    values.update(overrides)
    return ExtractedLine.model_validate(values)


def _extraction(line: ExtractedLine) -> QuoteExtraction:
    return QuoteExtraction(supplier_name="Meridian Supplies", currency="USD", lines=[line])


def test_clean_line_passes_and_offsets_are_repaired() -> None:
    extraction = _extraction(_line())
    assert post_check(extraction, [PAGE]) == []
    settled = settle(extraction, [PAGE])
    span = settled.lines[0].evidence
    assert PAGE.text[span.char_start : span.char_end] == span.quoted_text
    assert settled.lines[0].tax_included == "true"


def test_span_mismatch_fails() -> None:
    line = _line(
        evidence=SpanRef(page=1, char_start=0, char_end=5, quoted_text="Vinyl gloves 0.55")
    )
    codes = [failure.code for failure in post_check(_extraction(line), [PAGE])]
    assert codes == ["span_mismatch"]


def test_price_must_appear_in_span() -> None:
    codes = [f.code for f in post_check(_extraction(_line(quoted_price="0.65")), [PAGE])]
    assert codes == ["price_not_in_span", "total_mismatch"]


def test_total_mismatch_fails() -> None:
    page = PageText(number=1, text="Nitrile gloves, medium   1,000 each   0.55 / each   560.00\n")
    line = _line(
        line_total="560.00",
        tax_rate=None,
        field_spans=[],
        evidence=SpanRef(page=1, char_start=0, char_end=1, quoted_text=page.text.strip()),
    )
    codes = [f.code for f in post_check(_extraction(line), [page])]
    assert codes == ["total_mismatch"]


def test_currency_symbol_conflict_fails() -> None:
    page = PageText(number=1, text="Gloves  €0.55 / each\nPrices in USD\n")
    line = _line(
        quantity=None,
        line_total=None,
        tax_included="unknown",
        tax_rate=None,
        field_spans=[],
        evidence=SpanRef(page=1, char_start=0, char_end=1, quoted_text="Gloves  €0.55 / each"),
    )
    codes = [f.code for f in post_check(_extraction(line), [page])]
    assert codes == ["currency_symbol_conflict"]


def test_tax_included_requires_textual_support() -> None:
    page = PageText(number=1, text="Nitrile gloves, medium   1,000 each   0.55 / each   550.00\n")
    line = _line(tax_rate=None, field_spans=[])
    extraction = _extraction(line)
    assert post_check(extraction, [page]) == []
    assert settle(extraction, [page]).lines[0].tax_included == "unknown"


def test_tier_threshold_and_percent_parse_as_numbers() -> None:
    assert parse_decimal("1,000+") == Decimal("1000")
    assert parse_decimal("20%") == Decimal("20")
    assert parse_decimal("ten") is None


def test_total_net_of_stated_discount_passes() -> None:
    row = "Floor cleaner    List 10.00 / each, less 5% volume discount    Qty 120    Net 1,140.00"
    page = PageText(number=1, text=row + "\n")
    line = _line(
        description="Floor cleaner",
        quoted_price="10.00",
        quantity="120",
        line_total="1,140.00",
        discount_pct="5",
        tax_included="unknown",
        tax_rate=None,
        field_spans=[],
        evidence=SpanRef(page=1, char_start=0, char_end=1, quoted_text=page.text.strip()),
    )
    assert post_check(_extraction(line), [page]) == []


def test_not_a_number_fails() -> None:
    codes = [f.code for f in post_check(_extraction(_line(quantity="ten")), [PAGE])]
    assert codes == ["not_a_number"]
