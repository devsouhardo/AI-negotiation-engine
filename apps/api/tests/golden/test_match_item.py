"""Golden set: catalog descriptions matched only to bounded canonical candidates."""

import json
from pathlib import Path
from typing import cast

import pytest
from app.ai.match_item import choose_candidate
from app.ai.provider import Provider
from app.config import Settings

CASES_PATH = Path(__file__).parent / "match_item" / "cases.json"
CASSETTES = Path(__file__).parent / "cassettes"
CASES = json.loads(CASES_PATH.read_text(encoding="utf-8"))


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
async def test_golden(case: dict[str, object], settings: Settings) -> None:
    raw_candidates = case["candidates"]
    assert isinstance(raw_candidates, list)
    candidates = [str(value) for value in raw_candidates]
    provider = Provider(
        settings=settings.model_copy(update={"AI_MODEL_FAST": settings.AI_MODEL}),
        cassette_dir=CASSETTES,
    )

    result = await choose_candidate(
        provider,
        description=str(case["description"]),
        candidate_names=candidates,
        case=str(case["name"]),
    )

    expected_index = cast("int | None", case["expected_index"])
    assert result.candidate_index == expected_index

    expected_name = None if expected_index is None else candidates[int(expected_index)]
    auto_linked_name = (
        candidates[result.candidate_index]
        if result.candidate_index is not None and result.confidence >= 0.92
        else None
    )
    if auto_linked_name is not None:
        assert auto_linked_name == expected_name


__all__: list[str] = []
