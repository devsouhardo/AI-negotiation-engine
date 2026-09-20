"""Prompt-file registry guarantees."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

import app.ai.prompts as prompt_registry
import pytest
from app.ai.prompts import all_prompts, load
from syrupy.extensions.single_file import SingleFileSnapshotExtension, WriteMode

if TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion
    from syrupy.location import PyTestLocation

API_ROOT = Path(__file__).parents[2]
PREAMBLE_MARKER = "<!-- APRON PROMPT PREAMBLE -->"


class PromptSnapshotExtension(SingleFileSnapshotExtension):
    """Store each rendered prompt as a reviewable plain-text file."""

    _write_mode = WriteMode.TEXT
    file_extension = "txt"

    @classmethod
    def dirname(cls, *, test_location: PyTestLocation) -> str:
        return str(Path(test_location.filepath).parent / "__snapshots__" / "prompts")


def _write_prompt(root: Path, *, name: str, filename_version: int, version: int) -> None:
    (root / f"{name}.v{filename_version}.md").write_text(
        "\n".join(
            [
                "---",
                f"name: {name}",
                f"version: {version}",
                "schema: app.schemas.health.HealthResponse",
                'notes: "test prompt"',
                "---",
                f"Version {version} body.",
                "",
            ]
        ),
        encoding="utf-8",
    )


def _prompt_root(tmp_path: Path) -> Path:
    (tmp_path / "_preamble.md").write_text(
        f"{PREAMBLE_MARKER}\nShared safety rules.\n", encoding="utf-8"
    )
    return tmp_path


def test_load_picks_highest_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _prompt_root(tmp_path)
    _write_prompt(root, name="example", filename_version=1, version=1)
    _write_prompt(root, name="example", filename_version=12, version=12)
    monkeypatch.setattr(prompt_registry, "_PROMPTS_DIR", root)

    prompt = load("example")

    assert prompt.name == "example"
    assert prompt.version == "v12"
    assert prompt.system_text.endswith("Version 12 body.\n")


def test_front_matter_version_must_match_filename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _prompt_root(tmp_path)
    _write_prompt(root, name="example", filename_version=2, version=1)
    monkeypatch.setattr(prompt_registry, "_PROMPTS_DIR", root)

    with pytest.raises(ValueError, match=r"version.*filename"):
        all_prompts()


def test_every_prompt_includes_preamble() -> None:
    prompts = all_prompts()

    assert prompts
    assert all(prompt.system_text.startswith(PREAMBLE_MARKER) for prompt in prompts)


def test_every_referenced_prompt_exists() -> None:
    source_paths = [
        *API_ROOT.joinpath("app").rglob("*.py"),
        API_ROOT / "tests" / "unit" / "test_provider.py",
    ]
    referenced = {
        match.group(1)
        for raw_path in source_paths
        if (path := Path(raw_path)).is_file()
        if "complete_structured(" in (source := path.read_text())
        for match in re.finditer(r"\bload\([\"']([a-z][a-z0-9_]*)[\"']\)", source)
    }
    registered = {prompt.name for prompt in all_prompts()}

    assert referenced <= registered


def test_snapshot_ping_v1(snapshot: SnapshotAssertion) -> None:
    assert load("ping").system_text == snapshot.use_extension(PromptSnapshotExtension)
