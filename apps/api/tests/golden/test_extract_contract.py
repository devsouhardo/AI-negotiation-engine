"""Golden contract extraction cases replayed through the provider cassettes."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest
from app.ai.extract_contract import extract
from app.ai.provider import Provider
from app.integrations.pdf import Page
from app.integrations.pdf import extract as extract_pdf

CASES_DIR = Path(__file__).parent / "extract_contract" / "cases"
CASSETTES_DIR = Path(__file__).parent / "cassettes"

# Descriptive free-text fields the live model paraphrases (different case,
# whitespace, or how much surrounding wording it keeps); a containment match
# is accepted either direction. Everything else -- numbers, money, dates,
# kinds and enums -- must still match exactly (golden rule 2/6).
_FREE_TEXT_VALUE_FIELDS = frozenset({"scope", "index", "clause_ref"})
# frequency is a closed-ish value (annual, quarterly, semi-annual...), so
# containment would let "semi-annual" pass for "annual" -- a wrong fact, not
# a wording difference. Case/whitespace only, compared for exact equality.
_NORMALIZED_EXACT_VALUE_FIELDS = frozenset({"frequency"})
_IGNORED_VALUE_FIELDS = frozenset({"notes"})


def _normalize(text: str) -> str:
    return " ".join(text.split()).casefold()


def _value_matches(key: str, expected: object, actual: object) -> bool:
    if key in _IGNORED_VALUE_FIELDS:
        return True
    if isinstance(expected, str) and isinstance(actual, str):
        if key in _NORMALIZED_EXACT_VALUE_FIELDS:
            return _normalize(expected) == _normalize(actual)
        if key in _FREE_TEXT_VALUE_FIELDS:
            norm_expected, norm_actual = _normalize(expected), _normalize(actual)
            return norm_expected in norm_actual or norm_actual in norm_expected
    return expected == actual


def _constraint_matches(expected: Mapping[str, object], actual: Mapping[str, object]) -> bool:
    if expected["kind"] != actual["kind"]:
        return False
    expected_value = expected["value"]
    actual_value = actual["value"]
    assert isinstance(expected_value, dict)
    assert isinstance(actual_value, dict)
    keys = set(expected_value) | set(actual_value)
    return all(_value_matches(key, expected_value.get(key), actual_value.get(key)) for key in keys)


def _cases() -> list[tuple[str, dict[str, object]]]:
    return sorted(
        (path.stem, cast("dict[str, object]", json.loads(path.read_text(encoding="utf-8"))))
        for path in CASES_DIR.glob("*.json")
    )


CASES = _cases()


def _pages(fixture: dict[str, object]) -> list[Page]:
    pdf_path = fixture.get("pdf")
    if isinstance(pdf_path, str):
        parsed = extract_pdf((CASES_DIR / pdf_path).resolve().read_bytes())
        return parsed.pages
    raw_pages = fixture.get("pages")
    assert isinstance(raw_pages, list)
    pages: list[Page] = []
    for raw in raw_pages:
        assert isinstance(raw, dict)
        pages.append(Page(number=int(raw["number"]), text=str(raw["text"]), words=[]))
    return pages


@pytest.mark.asyncio
@pytest.mark.parametrize("name,fixture", CASES, ids=[name for name, _ in CASES])
async def test_golden(name: str, fixture: dict[str, object]) -> None:
    result = await extract(
        Provider(cassette_dir=CASSETTES_DIR),
        _pages(fixture),
        case=name,
        subject=("document", uuid4()),
    )
    expected = fixture["expected"]
    assert isinstance(expected, list)
    actual = [
        {"kind": constraint.kind, "value": constraint.value.model_dump(mode="json")}
        for constraint in result.constraints
    ]
    assert len(actual) == len(expected)
    assert all(
        _constraint_matches(cast("dict[str, object]", exp), act)
        for exp, act in zip(expected, actual, strict=True)
    )


__all__: list[str] = []
