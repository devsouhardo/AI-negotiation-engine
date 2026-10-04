"""Golden set: supplier quotes extracted through recorded provider cassettes (#225).

22 cases must pass the deterministic post-checks and match their expected
lines field by field; 3 must fail post-checks with the expected codes.
"""

import json
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from app.ai.extract_quote import extract_quote
from app.ai.provider import Provider
from app.models.document import Document, DocumentKind, DocumentStatus
from app.rules.quote_checks import parse_decimal, post_check, settle
from app.schemas.quote_extraction import ExtractedLine, PageText, QuoteExtraction, effective

CASES_DIR = Path(__file__).parent / "extract_quote" / "cases"
CASSETTES = Path(__file__).parent / "cassettes"
NUMERIC = frozenset(
    {
        "quoted_price",
        "pack_quantity",
        "quantity",
        "min_quantity",
        "line_total",
        "tax_rate",
        "freight_amount",
        "discount_amount",
        "discount_pct",
    }
)


def _cases() -> list[tuple[str, dict[str, object]]]:
    return sorted(
        (path.stem, json.loads(path.read_text(encoding="utf-8")))
        for path in CASES_DIR.glob("*.json")
    )


CASES = _cases()


def pages_of(fixture: dict[str, object]) -> list[PageText]:
    raw_pages = fixture["pages"]
    assert isinstance(raw_pages, list)
    return [PageText(number=int(page["number"]), text=str(page["text"])) for page in raw_pages]


def assert_line_matches(
    line: ExtractedLine, extraction: QuoteExtraction, expected: dict[str, object], where: str
) -> None:
    for field, wanted in expected.items():
        actual = effective(line, extraction, field)
        if field == "description":
            assert str(wanted).casefold() in str(actual).casefold(), f"{where}.description"
        elif field in NUMERIC:
            assert isinstance(actual, str), f"{where}.{field} missing"
            assert parse_decimal(actual) == Decimal(str(wanted).replace(",", "")), (
                f"{where}.{field}"
            )
        elif field == "site_hint":
            assert str(wanted).casefold() in str(actual).casefold(), f"{where}.site_hint"
        else:
            assert str(actual).strip().casefold() == str(wanted).casefold(), f"{where}.{field}"


@pytest.mark.gate
@pytest.mark.asyncio
@pytest.mark.parametrize("name,fixture", CASES, ids=[name for name, _ in CASES])
async def test_golden(name: str, fixture: dict[str, object]) -> None:
    provider = Provider(cassette_dir=CASSETTES)
    document = Document.new(
        tenant_id=uuid4(),
        storage_key="golden/document.pdf",
        filename="document.pdf",
        mime="application/pdf",
        sha256=uuid4().hex,
        kind=DocumentKind.QUOTE.value,
        status=DocumentStatus.CLASSIFIED.value,
        meta={},
    )
    pages = pages_of(fixture)
    extraction = await extract_quote(provider, document, pages, case=name)
    failures = post_check(extraction, pages)
    expected = fixture["expected"]
    assert isinstance(expected, dict)

    if "fails" in expected:
        codes = {failure.code for failure in failures}
        assert set(expected["fails"]) <= codes, failures
        return

    assert failures == [], failures
    settled = settle(extraction, pages)
    header = expected.get("header", {})
    assert isinstance(header, dict)
    for field, wanted in header.items():
        if field == "supplier_name":
            assert str(wanted).casefold() in str(settled.supplier_name).casefold()
        else:
            assert getattr(settled, field) == wanted, field
    expected_lines = expected["lines"]
    assert isinstance(expected_lines, list)
    assert len(settled.lines) == len(expected_lines), [line.description for line in settled.lines]
    for index, (line, wanted) in enumerate(zip(settled.lines, expected_lines, strict=True)):
        assert isinstance(wanted, dict)
        assert_line_matches(line, settled, wanted, f"line[{index}]")
        assert line.confidence >= 80, f"line[{index}].confidence"


__all__: list[str] = []
