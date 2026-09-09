"""Verify repository lint and type-checking guardrails."""

import ast
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
API_ROOT = REPO_ROOT / "apps" / "api"
PYPROJECT = API_ROOT / "pyproject.toml"
EM_DASH = chr(0x2014)


def test_mypy_strict_enabled() -> None:
    config = tomllib.loads(PYPROJECT.read_text())
    mypy = config["tool"]["mypy"]

    assert mypy["strict"] is True
    assert "app" in mypy["files"]


def test_ruff_selects_required_rule_families() -> None:
    config = tomllib.loads(PYPROJECT.read_text())
    selected = config["tool"]["ruff"]["lint"]["select"]

    for family in ["ANN", "DTZ", "S", "T20", "ASYNC", "B"]:
        assert family in selected


def test_no_float_columns_in_models() -> None:
    models_root = API_ROOT / "app" / "models"
    violations: list[str] = []

    for path in models_root.rglob("*.py"):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "mapped_column"
                and any(
                    isinstance(argument, ast.Name) and argument.id == "Float"
                    for argument in node.args
                )
            ):
                violations.append(str(path))
            if (
                isinstance(node, ast.Subscript)
                and isinstance(node.value, ast.Name)
                and node.value.id == "Mapped"
                and isinstance(node.slice, ast.Name)
                and node.slice.id == "float"
            ):
                violations.append(str(path))

    assert not violations, f"Float columns found in: {', '.join(violations)}"


def test_no_em_dash_in_repo_docs_and_source() -> None:
    patterns = [
        "docs/*.md",
        "apps/**/*.py",
        "apps/web/src/**/*.ts",
        "apps/web/src/**/*.tsx",
    ]
    paths = {
        path
        for pattern in patterns
        for path in REPO_ROOT.glob(pattern)
        if path.is_file() and ".venv" not in path.parts
    }
    violations = [
        str(path.relative_to(REPO_ROOT)) for path in sorted(paths) if EM_DASH in path.read_text()
    ]

    assert not violations, f"Em dash found in: {', '.join(violations)}"
