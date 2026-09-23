"""Deterministic post-checks on an extracted quote or invoice before any row is written.

The model in ``app/ai/extract_quote.py`` proposes strings and spans; nothing it
returns is trusted until this module has shown that every span really is on
its page and every number really is inside its span. A document with any
failure is never persisted: the caller routes it to review with the codes.

Offsets are the one thing repaired rather than failed: a model is bad at
counting characters but good at quoting, so when ``quoted_text`` is on the
page but not at the offsets given, ``settle`` moves the offsets to where the
text actually is. Quoted text that is nowhere on the page is ``span_mismatch``.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import cast

from app.schemas.quote_extraction import (
    NUMERIC_HEADER_FIELDS,
    NUMERIC_LINE_FIELDS,
    ExtractedLine,
    Extraction,
    PageText,
    SpanRef,
)

_TOTAL_TOLERANCE = Decimal("0.005")
_NUMBER = re.compile(r"\d(?:[\d,]*\d)?(?:\.\d+)?")
_WHITESPACE = re.compile(r"\s+")
# "inc VAT", "incl. tax", "including GST", "VAT inclusive", "prices include tax":
# the tax word must be next to the inclusion word, so a company's "Inc." never counts.
_TAX_WORD = r"(?:vat|tax|taxes|gst|sales tax|mwst|btw)"
_TAX_INCLUDED_WORDS = re.compile(
    rf"\b(?:inc(?:l|luding|lusive|ludes?)?\.?\s+(?:of\s+)?{_TAX_WORD}|{_TAX_WORD}\s+inc(?:l|luded|lusive)?\b)",
    re.IGNORECASE,
)
_SYMBOL_CURRENCY = {"€": "EUR", "£": "GBP", "$": "USD"}


@dataclass(frozen=True, slots=True)
class CheckFailure:
    """One reason an extraction cannot be persisted, keyed by line (0 = header)."""

    code: str
    line_no: int
    detail: str


def parse_decimal(raw: str | None) -> Decimal | None:
    """``Decimal`` from a value as written ("4,800.00", "20%"), or None if not a number."""

    if raw is None:
        return None
    # "1,000+" (a tier threshold) and "20%" are numbers as suppliers write them.
    cleaned = raw.strip().replace(",", "").rstrip("%+").strip()
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _squash(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def _page(pages: list[PageText], number: int) -> PageText | None:
    return next((page for page in pages if page.number == number), None)


def resolve_span(span: SpanRef, pages: list[PageText]) -> SpanRef | None:
    """The span with offsets that really hold ``quoted_text``, or None if it is not on the page."""

    page = _page(pages, span.page)
    if page is None:
        return None
    wanted = _squash(span.quoted_text)
    if not wanted:
        return None
    at_offsets = page.text[span.char_start : span.char_end]
    if _squash(at_offsets) == wanted:
        return span
    # Whitespace-insensitive search: each gap in the quote may be any run of whitespace.
    pattern = r"\s+".join(re.escape(part) for part in wanted.split(" "))
    match = re.search(pattern, page.text)
    if match is None:
        return None
    return span.model_copy(update={"char_start": match.start(), "char_end": match.end()})


def _numbers_in(text: str) -> set[Decimal]:
    values: set[Decimal] = set()
    for token in _NUMBER.findall(text):
        parsed = parse_decimal(token)
        if parsed is not None:
            values.add(parsed)
    return values


def _span_for(line: ExtractedLine, field: str) -> SpanRef:
    return next((fs.span for fs in line.field_spans if fs.field == field), line.evidence)


def _all_spans(line: ExtractedLine) -> list[SpanRef]:
    return [line.evidence, *(fs.span for fs in line.field_spans)]


def _check_line(  # noqa: PLR0912 -- one branch per documented check
    line: ExtractedLine, line_no: int, pages: list[PageText], header_currency: str | None
) -> list[CheckFailure]:
    failures: list[CheckFailure] = []
    resolved: dict[int, SpanRef] = {}
    for span in _all_spans(line):
        found = resolve_span(span, pages)
        if found is None:
            failures.append(
                CheckFailure(
                    "span_mismatch", line_no, f"not on page {span.page}: {span.quoted_text!r}"
                )
            )
        else:
            resolved[id(span)] = found
    if failures:
        return failures

    for field in NUMERIC_LINE_FIELDS:
        raw = getattr(line, field)
        if raw is None:
            continue
        value = parse_decimal(raw)
        if value is None:
            failures.append(CheckFailure("not_a_number", line_no, f"{field}={raw!r}"))
            continue
        span_text = resolved[id(_span_for(line, field))].quoted_text
        if value not in _numbers_in(span_text):
            code = "price_not_in_span" if field == "quoted_price" else "value_not_in_span"
            failures.append(CheckFailure(code, line_no, f"{field}={raw!r} not in {span_text!r}"))

    price = parse_decimal(line.quoted_price)
    quantity = parse_decimal(line.quantity)
    total = parse_decimal(line.line_total)
    if price is not None and quantity is not None and total is not None:
        gross = price * quantity
        # A printed total may be gross, or net of the discount the same line states.
        candidates = [gross]
        discount_pct = parse_decimal(line.discount_pct)
        discount_amount = parse_decimal(line.discount_amount)
        if discount_pct is not None:
            candidates.append(gross * (1 - discount_pct / 100))
        if discount_amount is not None:
            candidates.append(gross - discount_amount)
        if not any(
            expected != 0 and abs(expected - total) / expected <= _TOTAL_TOLERANCE
            for expected in candidates
        ):
            failures.append(
                CheckFailure("total_mismatch", line_no, f"{quantity} x {price} != {total}")
            )

    currency = line.currency or header_currency
    if line.currency is not None and header_currency not in (None, line.currency):
        failures.append(
            CheckFailure(
                "currency_symbol_conflict",
                line_no,
                f"line says {line.currency} but the document says {header_currency}",
            )
        )
    if currency is not None:
        span_text = resolved[id(line.evidence)].quoted_text
        for symbol, code in _SYMBOL_CURRENCY.items():
            if symbol in span_text and code != currency:
                failures.append(
                    CheckFailure(
                        "currency_symbol_conflict", line_no, f"{symbol!r} in span but {currency}"
                    )
                )
    return failures


def _header_text(extraction: Extraction, pages: list[PageText]) -> str:
    parts = []
    for field_span in extraction.header_spans:
        found = resolve_span(field_span.span, pages)
        if found is not None:
            parts.append(found.quoted_text)
    return " ".join(parts)


def post_check(extraction: Extraction, pages: list[PageText]) -> list[CheckFailure]:
    """Every failure across the header and lines; empty means the document may persist."""

    failures: list[CheckFailure] = []
    for field_span in extraction.header_spans:
        if resolve_span(field_span.span, pages) is None:
            failures.append(
                CheckFailure("span_mismatch", 0, f"header {field_span.field}: not on page")
            )
    if not failures:
        header_numbers = _numbers_in(_header_text(extraction, pages))
        for field in NUMERIC_HEADER_FIELDS:
            raw = getattr(extraction, field)
            if raw is None:
                continue
            value = parse_decimal(raw)
            if value is None:
                failures.append(CheckFailure("not_a_number", 0, f"{field}={raw!r}"))
            elif value not in header_numbers:
                failures.append(
                    CheckFailure(
                        "value_not_in_span", 0, f"header {field}={raw!r} not in a header span"
                    )
                )
    for index, line in enumerate(extraction.lines, start=1):
        failures.extend(_check_line(line, index, pages, extraction.currency))
    return failures


def _tax_supported(line: ExtractedLine, pages: list[PageText], header_text: str) -> bool:
    """Inclusion wording in the line's spans, the header spans, or the page text above the line."""

    texts = [header_text]
    for span in _all_spans(line):
        found = resolve_span(span, pages)
        if found is not None:
            texts.append(found.quoted_text)
    row = resolve_span(line.evidence, pages)
    page = _page(pages, line.evidence.page)
    if row is not None and page is not None:
        texts.append(page.text[: row.char_start])
    return any(_TAX_INCLUDED_WORDS.search(text) for text in texts)


def settle[E: Extraction](extraction: E, pages: list[PageText]) -> E:
    """The extraction with offsets repaired and unsupported ``tax_included`` downgraded.

    Call only after ``post_check`` returned no failures: a span that cannot be
    resolved is left as it was.
    """

    header_text = _header_text(extraction, pages)
    lines = []
    for line in extraction.lines:
        updates: dict[str, object] = {
            "evidence": resolve_span(line.evidence, pages) or line.evidence,
            "field_spans": [
                fs.model_copy(update={"span": resolve_span(fs.span, pages) or fs.span})
                for fs in line.field_spans
            ],
        }
        if line.tax_included == "true" and not _tax_supported(line, pages, header_text):
            updates["tax_included"] = "unknown"
        lines.append(line.model_copy(update=updates))
    header_spans = [
        fs.model_copy(update={"span": resolve_span(fs.span, pages) or fs.span})
        for fs in extraction.header_spans
    ]
    header_updates: dict[str, object] = {"lines": lines, "header_spans": header_spans}
    if extraction.tax_included == "true" and not _TAX_INCLUDED_WORDS.search(header_text):
        header_updates["tax_included"] = "unknown"
    return cast("E", extraction.model_copy(update=header_updates))


__all__ = ["CheckFailure", "parse_decimal", "post_check", "resolve_span", "settle"]
