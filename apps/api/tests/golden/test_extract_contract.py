"""Golden contract extraction cases replayed through the provider cassettes."""

import json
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
    assert actual == expected


__all__: list[str] = []
