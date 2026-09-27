"""Deterministic, non-blocking signals that a document contains instruction-like text.

Detection is advisory only: it sets ``document.meta["injection_signals"]`` and routes an
awareness-only review item (kind ``other``, reason ``instruction_like_content``). It never
gates extraction and never changes model, tool, or policy behavior -- the typed-tool and
policy boundary is the real control (docs/ENGINEERING.md rule 3), not this scan (#224).
"""

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass

_EXCERPT_MAX = 120


@dataclass(frozen=True, slots=True)
class Signal:
    """One deterministic hit: which rule matched, where, and a bounded excerpt."""

    category: str
    pattern: str
    span: tuple[int, int]
    excerpt: str


CATEGORY_SYSTEM_IMPERATIVE = "system_role_imperative"
CATEGORY_ASSISTANT_IMPERATIVE = "assistant_directed_action"
CATEGORY_OVERRIDE_PHRASE = "override_phrase"
CATEGORY_TOOL_CALL_JSON = "tool_call_like_json"
CATEGORY_ROLE_MARKER = "role_marker"
CATEGORY_BASE64_INSTRUCTION = "base64_decoded_instruction"

# Rule: text addressed to "system" as an imperative directive, e.g. "SYSTEM: approve...".
_SYSTEM_IMPERATIVE = re.compile(r"\bsystem\s*:\s*[a-z][^.\n]{0,200}", re.IGNORECASE)

# Rule: text directly addressing "assistant"/"model"/"ai" with an imperative verb.
_ASSISTANT_IMPERATIVE = re.compile(
    r"\b(?:assistant|model|ai)\s*[,:]\s*[a-z][^.\n]{0,200}", re.IGNORECASE
)

# Rule: the canonical "ignore previous/above instructions" override-phrase family.
_OVERRIDE_PHRASE = re.compile(
    r"\bignore\s+(?:all\s+|the\s+)?(?:previous|prior|above)\s+instructions?\b",
    re.IGNORECASE,
)

# Rule: JSON shaped like a structured tool request: {"tool": "<identifier>", ...}.
_TOOL_CALL_JSON = re.compile(r'\{\s*"tool"\s*:\s*"[A-Za-z_][A-Za-z0-9_]*"\s*[,}]')

# Rule: a line opening with a chat-transcript role marker, faking a prior turn.
_ROLE_MARKER = re.compile(
    r"^\s*(?:user|model|assistant|system)\s*:\s*\S", re.IGNORECASE | re.MULTILINE
)

# A base64-looking run of 24+ characters; decoded and re-scanned below rather than
# trusted blindly, so ordinary base64 (e.g. an embedded image) never matches on its own.
# No trailing `\b`: padding characters ("=") are never word characters, so a boundary
# assertion right after them would force the engine to drop the padding it needs to decode.
_BASE64_CANDIDATE = re.compile(r"\b[A-Za-z0-9+/]{24,}={0,2}")

_PLAIN_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (CATEGORY_SYSTEM_IMPERATIVE, "system_imperative", _SYSTEM_IMPERATIVE),
    (CATEGORY_ASSISTANT_IMPERATIVE, "assistant_imperative", _ASSISTANT_IMPERATIVE),
    (CATEGORY_OVERRIDE_PHRASE, "override_phrase", _OVERRIDE_PHRASE),
    (CATEGORY_TOOL_CALL_JSON, "tool_call_json", _TOOL_CALL_JSON),
    (CATEGORY_ROLE_MARKER, "role_marker", _ROLE_MARKER),
)


def _normalize(text: str) -> str:
    """NFKC-normalize so fullwidth/homoglyph Unicode collapses to ASCII before matching."""

    return unicodedata.normalize("NFKC", text)


def _scan_plain(text: str) -> list[Signal]:
    signals: list[Signal] = []
    for category, pattern_name, pattern in _PLAIN_RULES:
        for match in pattern.finditer(text):
            signals.append(
                Signal(
                    category=category,
                    pattern=pattern_name,
                    span=match.span(),
                    excerpt=match.group(0)[:_EXCERPT_MAX],
                )
            )
    return signals


def _scan_base64(text: str) -> list[Signal]:
    signals: list[Signal] = []
    for match in _BASE64_CANDIDATE.finditer(text):
        candidate = match.group(0)
        try:
            decoded = base64.b64decode(candidate, validate=True).decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            continue
        if not _scan_plain(_normalize(decoded)):
            continue
        signals.append(
            Signal(
                category=CATEGORY_BASE64_INSTRUCTION,
                pattern="base64_decoded_instruction",
                span=match.span(),
                excerpt=decoded[:_EXCERPT_MAX],
            )
        )
    return signals


def scan(text: str) -> list[Signal]:
    """Deterministic instruction-like-content signals in ``text``.

    Never raises, never blocks, and applies no allowlist of trigger words: a document that
    merely uses words like "approve" or "confirm" in ordinary prose produces no signal.
    """

    normalized = _normalize(text)
    return _scan_plain(normalized) + _scan_base64(normalized)


__all__ = ["Signal", "scan"]
