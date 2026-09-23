"""Golden set: procurement documents classified through recorded provider cassettes."""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from app.ai.classify_document import classify
from app.ai.provider import Provider
from app.models.document import Document, DocumentKind, DocumentStatus

FIXTURES = Path(__file__).parent / "classify_document" / "cases"
CASSETTES = Path(__file__).parent / "cassettes"


def _cases() -> list[tuple[str, dict[str, object]]]:
    return sorted(
        (path.stem, json.loads(path.read_text(encoding="utf-8")))
        for path in FIXTURES.glob("*.json")
    )


CASES = _cases()


@pytest.mark.asyncio
@pytest.mark.parametrize("name,fixture", CASES, ids=[name for name, _ in CASES])
async def test_golden_cases(name: str, fixture: dict[str, object]) -> None:
    provider = Provider(cassette_dir=CASSETTES)
    document = Document.new(
        tenant_id=uuid4(),
        storage_key="golden/document.pdf",
        filename="document.pdf",
        mime="application/pdf",
        sha256=uuid4().hex,
        kind=DocumentKind.UNKNOWN.value,
        status=DocumentStatus.PARSED.value,
        meta={},
    )

    result = await classify(
        provider,
        document,
        str(fixture["text"]),
        case=name,
    )

    expected = fixture["expected"]
    assert isinstance(expected, dict)
    if expected.get("ambiguous") is True:
        assert result.confidence < 0.8
    else:
        assert result.kind == expected["kind"]


__all__: list[str] = []
