"""Pure, page-relative chunking for extracted document text."""

import re
from dataclasses import dataclass

from app.integrations.pdf import Page

_CHARS_PER_TOKEN = 4
_BOUNDARY_LOOKBACK = 0.5
_PARAGRAPH_BREAK = re.compile(r"\n(?:[ \t]*\n)+")
_SENTENCE_END = re.compile(r"""[.!?]["')]*(?=\s|$)""")


@dataclass(frozen=True, slots=True)
class Chunk:
    """One text span with offsets into its source page."""

    page: int
    ordinal: int
    char_start: int
    char_end: int
    text: str


def _last_boundary(
    pattern: re.Pattern[str], text: str, start: int, end: int, minimum: int
) -> int | None:
    candidates = [
        match.end() for match in pattern.finditer(text, start, end) if match.end() >= minimum
    ]
    return candidates[-1] if candidates else None


def _chunk_end(text: str, start: int, maximum: int) -> int:
    """Choose a semantic boundary close to the target without cutting a word."""

    if maximum >= len(text):
        return len(text)

    minimum = start + int((maximum - start) * _BOUNDARY_LOOKBACK)
    paragraph_end = _last_boundary(_PARAGRAPH_BREAK, text, start, maximum, minimum)
    if paragraph_end is not None:
        return paragraph_end

    sentence_end = _last_boundary(_SENTENCE_END, text, start, maximum, minimum)
    if sentence_end is not None:
        return sentence_end

    whitespace_end = max(
        (index + 1 for index in range(minimum, maximum) if text[index].isspace()),
        default=0,
    )
    if whitespace_end:
        return whitespace_end

    # A single long word may exceed the target. Extending to its end preserves
    # the source text and honors the stronger never-split-a-word contract.
    next_whitespace = next(
        (index + 1 for index in range(maximum, len(text)) if text[index].isspace()),
        len(text),
    )
    return next_whitespace


def _overlap_start(text: str, previous_start: int, previous_end: int, overlap: int) -> int:
    """Move the next span back by an approximate character-based token overlap."""

    if overlap == 0:
        return previous_end

    desired = max(previous_start + 1, previous_end - overlap)
    before = [
        index + 1
        for index in range(previous_start, min(desired, len(text)))
        if text[index].isspace()
    ]
    if before:
        candidate = before[-1]
    else:
        candidate = next(
            (
                index + 1
                for index in range(desired, min(previous_end, len(text)))
                if text[index].isspace()
            ),
            previous_end,
        )
    if candidate <= previous_start:
        return previous_end
    return candidate


def chunk_pages(
    pages: list[Page], target_tokens: int = 800, overlap_tokens: int = 100
) -> list[Chunk]:
    """Chunk pages using a four-characters-per-token estimate.

    Boundaries prefer paragraph breaks, then sentence ends, then whitespace;
    offsets always slice back to the exact source page text. Ordinals increase
    across the full document, while overlap remains local to each page.
    """

    if target_tokens <= 0:
        raise ValueError("target_tokens must be positive")
    if overlap_tokens < 0 or overlap_tokens >= target_tokens:
        raise ValueError("overlap_tokens must be non-negative and smaller than target_tokens")

    target_chars = target_tokens * _CHARS_PER_TOKEN
    overlap_chars = overlap_tokens * _CHARS_PER_TOKEN
    chunks: list[Chunk] = []

    for page in pages:
        if not page.text:
            continue
        start = 0
        while start < len(page.text):
            end = _chunk_end(page.text, start, min(start + target_chars, len(page.text)))
            if end <= start:
                raise RuntimeError("chunking failed to advance within a page")
            chunks.append(
                Chunk(
                    page=page.number,
                    ordinal=len(chunks),
                    char_start=start,
                    char_end=end,
                    text=page.text[start:end],
                )
            )
            if end >= len(page.text):
                break
            start = _overlap_start(page.text, start, end, overlap_chars)

    return chunks


__all__ = ["Chunk", "chunk_pages"]
