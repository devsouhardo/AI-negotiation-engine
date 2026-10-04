"""Rule 11 lint (#542): a real model id literal anywhere in apps/api fails boundaries.py."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[4] / "scripts" / "lint"))
import boundaries  # type: ignore[import-not-found]

# Built by concatenation so this file does not carry the literals it tests for.
REAL_IDS = [
    "text-embedding" + "-005",
    "text-multilingual-embedding" + "-002",
    "gemini" + "-embedding-001",
    "gemini" + "-2.5-flash",
    "gemini" + "-flash-latest",
]


@pytest.mark.parametrize("model_id", REAL_IDS)
def test_real_model_id_literal_is_a_finding(model_id: str) -> None:
    assert boundaries.MODEL_ID_PATTERN.search(f'model="{model_id}"')


@pytest.mark.parametrize(
    "text",
    [
        "placeholder-embed-model-a",
        "test-embed-model",
        "test-model",
        "Google Gemini is the provider",
    ],
)
def test_placeholders_and_prose_pass(text: str) -> None:
    assert not boundaries.MODEL_ID_PATTERN.search(text)


def test_apps_api_has_no_model_id_literal() -> None:
    assert boundaries.lint_model_ids() == []
