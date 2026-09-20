"""Golden set: 20 real supplier replies classified via replayed model cassettes."""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from app.ai.classify_reply import classify_reply
from app.ai.provider import Provider

FIXTURES = Path(__file__).parent / "classify_reply"
CASSETTES = Path(__file__).parent / "cassettes"


def _cases() -> list[tuple[str, dict[str, object]]]:
    return sorted(
        (path.stem, json.loads(path.read_text(encoding="utf-8")))
        for path in FIXTURES.glob("*.json")
    )


CASES = _cases()


@pytest.mark.asyncio
@pytest.mark.parametrize("name,fixture", CASES, ids=[name for name, _ in CASES])
async def test_golden(name: str, fixture: dict[str, object]) -> None:
    provider = Provider(cassette_dir=CASSETTES)

    result = await classify_reply(
        provider,
        last_sent_body=str(fixture["last_sent"]),
        reply_body=str(fixture["reply"]),
        subject_id=uuid4(),
        case=name,
    )

    expected = fixture["expected"]
    assert isinstance(expected, dict)
    assert result.value.kind == expected["kind"]
    assert result.value.counter_price == expected["counter_price"]


def test_golden_set_has_twenty_cases() -> None:
    assert len(CASES) == 20


__all__: list[str] = []
