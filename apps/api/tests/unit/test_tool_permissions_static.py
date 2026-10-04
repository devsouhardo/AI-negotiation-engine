"""Tool permission matrix, static half (#275): fixed in code, unreachable from the model."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import check_ai_imports  # type: ignore[import-not-found]  # noqa: I001

from app.ai.tools import TOOL_MATRIX
from app.tools import permissions as screen

MODEL_FACING_TOOLS = frozenset(
    {
        "extract_quote",
        "classify_document",
        "extract_contract",
        "classify_reply",
        "draft_ask",
        "search_evidence",
        "send_supplier_message",
    }
)


@pytest.mark.gate
def test_ai_modules_cannot_reach_mutating_services() -> None:
    assert check_ai_imports.forbidden_edges(check_ai_imports.import_graph()) == []


def test_only_send_tool_calls_graph_send_mail() -> None:
    assert check_ai_imports.send_callers() <= {"app.tools.send"}


def test_matrix_has_exact_tool_set() -> None:
    assert set(TOOL_MATRIX) == MODEL_FACING_TOOLS
    assert all(spec.name == name for name, spec in TOOL_MATRIX.items())
    assert TOOL_MATRIX["send_supplier_message"].allowed_callers == frozenset(
        {"app.services.negotiations"}
    )
    assert all(spec.allowed_callers for spec in TOOL_MATRIX.values())


@pytest.mark.gate
def test_forbidden_tools_absent() -> None:
    assert not {"create_po", "change_policy", "modify_contract"} & set(TOOL_MATRIX)


def test_dispatch_registry_agrees_with_screen_matrix() -> None:
    """Every dispatchable tool is one the activity screen (#272) shows the agent may call."""

    for name in TOOL_MATRIX:
        assert screen.TOOL_MATRIX[name].agent_may_call, name
    human_only = ("create_po", "change_policy", "modify_contract")
    assert all(not screen.TOOL_MATRIX[name].agent_may_call for name in human_only)


def test_script_reports_clean() -> None:
    assert check_ai_imports.main() == 0
