"""Load and validate versioned system prompts from package data."""

import re
from pathlib import Path

import yaml  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai.provider import Prompt

_PROMPTS_DIR = Path(__file__).parent
_PROMPT_FILE = re.compile(r"^(?P<name>[a-z][a-z0-9_]*)\.v(?P<version>[1-9][0-9]*)\.md$")
_FRONT_MATTER_DELIMITER = "---"


class _PromptMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    version: int = Field(ge=1)
    schema_path: str = Field(alias="schema", pattern=r"^(?:[A-Za-z_]\w*\.)+[A-Za-z_]\w*$")
    notes: str = Field(min_length=1)


def _front_matter(path: Path) -> tuple[_PromptMetadata, str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or lines[0] != _FRONT_MATTER_DELIMITER:
        raise ValueError(f"prompt front matter is missing: {path.name}")
    try:
        closing = lines.index(_FRONT_MATTER_DELIMITER, 1)
    except ValueError as error:
        raise ValueError(f"prompt front matter is not closed: {path.name}") from error

    try:
        raw_metadata = yaml.safe_load("\n".join(lines[1:closing]))
        metadata = _PromptMetadata.model_validate(raw_metadata)
    except (yaml.YAMLError, ValidationError) as error:
        raise ValueError(f"prompt front matter is invalid: {path.name}: {error}") from error

    body = "\n".join(lines[closing + 1 :]).strip()
    if not body:
        raise ValueError(f"prompt system text is empty: {path.name}")
    return metadata, body


def _load_path(path: Path, preamble: str) -> Prompt:
    match = _PROMPT_FILE.fullmatch(path.name)
    if match is None:
        raise ValueError(f"invalid prompt filename: {path.name}")
    metadata, body = _front_matter(path)
    filename_name = match.group("name")
    filename_version = int(match.group("version"))
    if metadata.name != filename_name:
        raise ValueError(f"prompt name {metadata.name!r} does not match filename {filename_name!r}")
    if metadata.version != filename_version:
        raise ValueError(
            f"prompt version {metadata.version} does not match filename version {filename_version}"
        )
    return Prompt(
        name=metadata.name,
        version=f"v{metadata.version}",
        system_text=f"{preamble.rstrip()}\n\n{body}\n",
    )


def all_prompts() -> tuple[Prompt, ...]:
    """Return every retained prompt version in deterministic order."""

    preamble_path = _PROMPTS_DIR / "_preamble.md"
    preamble = preamble_path.read_text(encoding="utf-8").strip()
    if not preamble:
        raise ValueError("prompt preamble is empty")

    def path_key(path: Path) -> tuple[str, int]:
        match = _PROMPT_FILE.fullmatch(path.name)
        if match is None:
            raise ValueError(f"invalid prompt filename: {path.name}")
        return match.group("name"), int(match.group("version"))

    paths = sorted(_PROMPTS_DIR.glob("*.v*.md"), key=path_key)
    return tuple(_load_path(path, preamble) for path in paths)


def load(name: str) -> Prompt:
    """Load the highest retained version of ``name``."""

    matches = [prompt for prompt in all_prompts() if prompt.name == name]
    if not matches:
        raise KeyError(f"prompt not found: {name}")
    return max(matches, key=lambda prompt: int(prompt.version.removeprefix("v")))


__all__ = ["all_prompts", "load"]
