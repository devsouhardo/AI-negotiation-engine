"""Golden set for line-type classification."""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from app.ai.classify_line import classify
from app.ai.provider import Provider
from app.config import Settings
from app.models.enums import LineType
from app.rules.line_type import classify_by_rules

CASES_PATH = Path(__file__).parent / "classify_line" / "cases.json"
CASSETTES = Path(__file__).parent / "cassettes"
CASES = json.loads(CASES_PATH.read_text(encoding="utf-8"))


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
async def test_golden(case: dict[str, object], settings: Settings) -> None:
    description = str(case["description"])
    amount = Decimal(str(case["amount"]))
    hint = str(case.get("hint", "goods"))
    expected = LineType(str(case["expected"]))
    rule = classify_by_rules(description, amount, hint)
    if rule is not None:
        actual = rule
        assert case["decided_by"] == "rule"
    else:
        provider = Provider(
            settings=settings.model_copy(update={"AI_MODEL_FAST": settings.AI_MODEL}),
            cassette_dir=CASSETTES,
        )
        decisions = await classify(
            provider,
            [{"description": description, "amount": str(amount), "hint": hint}],
            case=str(case["name"]),
        )
        assert len(decisions) == 1
        actual = (
            LineType(decisions[0].line_type) if decisions[0].confidence >= 0.8 else LineType.OTHER
        )
        assert case["decided_by"] == "model"
        assert decisions[0].confidence >= 0.8
        assert actual is LineType(str(case["model_expected"]))
    if expected is LineType.GOODS:
        assert actual not in {LineType.FREIGHT, LineType.DISCOUNT}
    assert actual is expected


__all__: list[str] = []
