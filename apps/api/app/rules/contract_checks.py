"""Deterministic validation for model-extracted contract constraints."""

import calendar
import re
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Protocol

from pydantic import BaseModel

_ALLOWED_KINDS = frozenset(
    {
        "dates",
        "pricing",
        "min_volume",
        "payment_terms",
        "renewal",
        "termination",
        "exclusivity",
        "price_adjustment",
        "confidentiality",
    }
)
_NUMBER = re.compile(r"(?<![\w])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?(?![\w])")
_PERCENT_FIELDS = frozenset({"cap_pct", "discount_pct"})
_MONTH_NAMES = {name.lower() for name in calendar.month_name[1:]} | {
    name.lower() for name in calendar.month_abbr[1:]
}


class _Constraint(Protocol):
    @property
    def kind(self) -> str: ...

    @property
    def value(self) -> BaseModel: ...

    @property
    def page(self) -> int: ...

    @property
    def char_start(self) -> int: ...

    @property
    def char_end(self) -> int: ...

    @property
    def clause_text(self) -> str: ...

    @property
    def confidence(self) -> Decimal: ...


class _Extraction(Protocol):
    @property
    def constraints(self) -> Sequence[_Constraint]: ...


def _number_occurs(number: Decimal, text: str) -> bool:
    for match in _NUMBER.finditer(text):
        try:
            if Decimal(match.group().rstrip("%").replace(",", "")) == number:
                return True
        except InvalidOperation:
            continue
    return False


def _date_occurs(value: date, text: str) -> bool:
    if value.isoformat() in text:
        return True
    month_names = {
        calendar.month_name[value.month].lower(),
        calendar.month_abbr[value.month].lower(),
    }
    lowered = text.lower()
    return (
        _number_occurs(Decimal(value.year), text)
        and _number_occurs(Decimal(value.day), text)
        and any(re.search(rf"\b{re.escape(name)}\b", lowered) for name in month_names)
    )


def _check_numbers(  # noqa: PLR0912 -- each branch handles one Python value category
    value: object, text: str, key: str | None = None
) -> None:
    if value is None or isinstance(value, (bool, date)):
        return
    if isinstance(value, Decimal):
        if not _number_occurs(value, text):
            raise ValueError(f"model number {value} is not present in its clause span")
        if key in _PERCENT_FIELDS and not Decimal(0) <= value <= Decimal(100):
            raise ValueError(f"{key} must be between 0 and 100")
        if key == "notice_days" and value <= 0:
            raise ValueError("notice days must be positive")
        return
    if isinstance(value, int):
        number = Decimal(value)
        if not _number_occurs(number, text):
            raise ValueError(f"model number {value} is not present in its clause span")
        if key == "notice_days" and value <= 0:
            raise ValueError("notice days must be positive")
        return
    if isinstance(value, str):
        for match in _NUMBER.finditer(value):
            number_text = match.group().rstrip("%").replace(",", "")
            try:
                number = Decimal(number_text)
            except InvalidOperation:
                continue
            if not _number_occurs(number, text):
                raise ValueError(f"model number {number_text} is not present in its clause span")
        return
    if isinstance(value, Mapping):
        for nested_key, nested in value.items():
            _check_numbers(nested, text, str(nested_key))
        return
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for nested in value:
            _check_numbers(nested, text)


def _check_explicit_negative(constraint: _Constraint) -> None:
    text = constraint.clause_text.lower()
    value = constraint.value.model_dump(mode="python")
    if (
        constraint.kind == "exclusivity"
        and value.get("exclusive") is False
        and not re.search(r"\bnon[- ]exclusive\b|\bnot exclusive\b|\bno exclusivity\b", text)
    ):
        raise ValueError("a false exclusivity value needs explicit clause text")
    if (
        constraint.kind == "confidentiality"
        and value.get("restricts_price_disclosure") is False
        and not re.search(
            r"\b(?:may be disclosed|may disclose|not confidential|not restricted)\b", text
        )
    ):
        raise ValueError("a false confidentiality value needs explicit clause text")
    if (
        constraint.kind == "renewal"
        and value.get("auto") is False
        and not re.search(
            r"\b(?:does not|will not) automatically renew\b|\bno automatic renewal\b", text
        )
    ):
        raise ValueError("a false renewal value needs explicit clause text")


def validate_extraction(  # noqa: PLR0912 -- each extraction invariant has a separate check
    extraction: _Extraction, page_texts: Mapping[int, str]
) -> None:
    """Raise when a kind, value, page span, or clause-grounded number is invalid."""

    for constraint in extraction.constraints:
        if constraint.kind not in _ALLOWED_KINDS:
            raise ValueError(f"unknown contract constraint kind: {constraint.kind}")
        page_text = page_texts.get(constraint.page)
        if page_text is None:
            raise ValueError(f"constraint page {constraint.page} is not available")
        if constraint.char_start < 0 or constraint.char_end <= constraint.char_start:
            raise ValueError("clause span offsets are invalid")
        if constraint.char_end > len(page_text):
            raise ValueError("clause span extends past the page text")
        if page_text[constraint.char_start : constraint.char_end] != constraint.clause_text:
            raise ValueError("clause span does not match the supplied page text")
        if not Decimal(0) <= constraint.confidence <= Decimal(1):
            raise ValueError("confidence must be between 0 and 1")

        value = constraint.value.model_dump(mode="python")
        if constraint.kind == "dates":
            effective_at = value.get("effective_at")
            expires_at = value.get("expires_at")
            if effective_at is None and expires_at is None:
                raise ValueError("a dates constraint must include at least one date")
            if isinstance(effective_at, date) and not _date_occurs(
                effective_at, constraint.clause_text
            ):
                raise ValueError("effective_at is not present in its clause span")
            if isinstance(expires_at, date) and not _date_occurs(
                expires_at, constraint.clause_text
            ):
                raise ValueError("expires_at is not present in its clause span")
            if (
                isinstance(effective_at, date)
                and isinstance(expires_at, date)
                and expires_at <= effective_at
            ):
                raise ValueError("expires_at must be after effective_at")
        else:
            _check_numbers(value, constraint.clause_text)
            if constraint.kind == "price_adjustment":
                cap_pct = value.get("cap_pct")
                if cap_pct is not None:
                    parsed_cap = Decimal(str(cap_pct))
                    if not Decimal(0) <= parsed_cap <= Decimal(100):
                        raise ValueError("cap_pct must be between 0 and 100")
            if constraint.kind == "payment_terms":
                discount_pct = value.get("discount_pct")
                if discount_pct is not None:
                    parsed_discount = Decimal(str(discount_pct))
                    if not Decimal(0) <= parsed_discount <= Decimal(100):
                        raise ValueError("discount_pct must be between 0 and 100")
        _check_explicit_negative(constraint)


__all__ = ["validate_extraction"]
