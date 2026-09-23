#!/usr/bin/env python3
"""Validate pull-request titles against APRON's commit convention."""

from __future__ import annotations

import re
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

TITLE_PATTERN = (
    r"^(feat|fix|chore|test|docs|ops|refactor|perf)"
    r"(\((api|web|ai|integrations|infra|security)\))?"
    r"(!)?: [a-z0-9].{9,}$"
)
TITLE_RE = re.compile(TITLE_PATTERN)
ALLOWED_TYPES = ("feat", "fix", "chore", "test", "docs", "ops", "refactor", "perf")
ALLOWED_SCOPES = ("api", "web", "ai", "integrations", "infra", "security")

# Keep this list plain and reviewable. These words must never appear in a PR title.
DENY_LIST = [
    "Generated",
    "Co-Authored",
    "ChatGPT",
    "Codex",
    "Claude",
    "Gemini",
    "Copilot",
    "Cursor",
    "Cline",
    "Windsurf",
    "Devin",
    "Aider",
    "Roo Code",
    "Amazon Q",
]

# Acronyms and proper names may remain capitalized as the first subject word.
SUBJECT_CASE_ALLOWLIST = {
    "PR",
    "API",
    "CI",
    "RLS",
    "JWT",
    "JWKS",
    "SQL",
    "HTTP",
    "URL",
    "JSON",
    "CODEOWNERS",
    "GitHub",
    "OAuth",
    "SDK",
    "Better",
    "Cloudflare",
    "Harbor",
    "CSV",
    "FX",
    "Dockerfile",
    "PDF",
    "OpenAPI",
}


def _type_and_scope(title: str) -> tuple[str | None, str | None, bool]:
    """Return the commit type, scope, and whether a scope was provided."""

    type_match = re.match(r"^(?P<type>[a-z]+)", title)
    if type_match is None:
        return None, None, False

    commit_type = type_match.group("type")
    remainder = title[type_match.end() :]
    if remainder.startswith("("):
        scope_match = re.match(r"^\((?P<scope>[^)]+)\)", remainder)
        if scope_match is not None:
            return commit_type, scope_match.group("scope"), True
    return commit_type, None, False


def validate(title: str) -> list[str]:
    """Return human-readable problems found in a pull-request title."""

    problems: list[str] = []
    separator = title.find(": ")
    subject = title[separator + 2 :] if separator >= 0 else ""
    first_word_raw = subject.split(maxsplit=1)[0] if subject else ""
    # Strip trailing punctuation (e.g. the comma in "Dockerfile, GHCR image...")
    # so an allowlisted word followed directly by punctuation still matches.
    first_word = first_word_raw.rstrip(",.:;")
    pattern_title = title
    if first_word in SUBJECT_CASE_ALLOWLIST and subject and subject[0].isupper():
        pattern_title = title[: separator + 2] + subject[0].lower() + subject[1:]
    if TITLE_RE.fullmatch(pattern_title) is None:
        problems.append(
            "title must match conventional commit format: <type>(<scope>)!: <lowercase subject>"
        )

    commit_type, scope, has_scope = _type_and_scope(title)
    if commit_type not in ALLOWED_TYPES:
        problems.append(f"type must be one of: {', '.join(ALLOWED_TYPES)}")
    elif commit_type not in ("docs", "ops") and not has_scope:
        problems.append(
            f"{commit_type} commits require a scope; allowed scopes: {', '.join(ALLOWED_SCOPES)}"
        )
    if commit_type in ALLOWED_TYPES and has_scope and scope not in ALLOWED_SCOPES:
        problems.append(f"scope must be one of: {', '.join(ALLOWED_SCOPES)}")

    if (
        first_word not in SUBJECT_CASE_ALLOWLIST
        and subject
        and subject[0].isalpha()
        and not subject[0].islower()
    ):
        problems.append("subject must start with a lowercase character")
    if title.endswith("."):
        problems.append("title must not end with a period")
    if "—" in title:
        problems.append("title must not contain an em dash")

    lowered_title = title.casefold()
    for denied in DENY_LIST:
        if denied.casefold() in lowered_title:
            problems.append(f"title must not contain attribution or AI-tool name: {denied}")

    return problems


def main(arguments: Sequence[str] | None = None) -> int:
    """Run the title validator as a command-line program."""

    args = list(sys.argv[1:] if arguments is None else arguments)
    if len(args) != 1:
        sys.stderr.write(f"usage: {sys.argv[0]} TITLE\n")
        return 2

    problems = validate(args[0])
    for problem in problems:
        sys.stdout.write(f"{problem}\n")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
