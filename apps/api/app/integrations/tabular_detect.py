"""Encoding, delimiter and header-row detection for the tabular parser."""

import csv
import re
from collections.abc import Sequence

_DELIMITER_CANDIDATES = (",", ";", "\t", "|")
_HEADER_NON_EMPTY_RATIO = 0.6
_NUMERIC_LOOSE = re.compile(r"^-?\d[\d,.]*$")


class TabularParseError(Exception):
    """Raised when a tabular file cannot be parsed into typed rows."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SheetNotFound(TabularParseError):  # noqa: N818 -- name comes from issue 192
    """Raised when a requested XLSX sheet name does not exist in the workbook."""


def detect_encoding(head: bytes) -> str:
    """Guess the text encoding of a tabular file from its first bytes."""

    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"
    if head[:3] == b"\xef\xbb\xbf":
        return "utf-8-sig"
    try:
        head.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return "cp1252"
    return "utf-8"


def _column_count(text: str, delimiter: str) -> list[int]:
    lines = [line for line in text.splitlines() if line.strip()][:20]
    reader = csv.reader(lines, delimiter=delimiter)
    return [len(row) for row in reader]


def sniff_delimiter(text: str) -> str:
    """Pick the field delimiter, preferring consistent column counts."""

    try:
        guess = csv.Sniffer().sniff(text, delimiters=",;\t|").delimiter
    except csv.Error:
        guess = ","

    counts = _column_count(text, guess)
    if counts and len(set(counts)) == 1:
        return guess

    for candidate in _DELIMITER_CANDIDATES:
        if candidate == guess:
            continue
        candidate_counts = _column_count(text, candidate)
        if candidate_counts and len(set(candidate_counts)) == 1:
            return candidate

    return guess


def _is_numeric_cell(cell: object) -> bool:
    if isinstance(cell, bool):
        return False
    if isinstance(cell, (int, float)):
        return True
    if isinstance(cell, str):
        return bool(_NUMERIC_LOOSE.match(cell.strip()))
    return False


def find_header_row(rows: Sequence[Sequence[object]]) -> int:
    """Return the index of the header row: mostly text, followed by a numeric row."""

    for index in range(len(rows) - 1):
        row = rows[index]
        if not row:
            continue
        non_empty_strings = sum(1 for cell in row if isinstance(cell, str) and cell.strip())
        if non_empty_strings / len(row) < _HEADER_NON_EMPTY_RATIO:
            continue
        next_row = rows[index + 1]
        if any(_is_numeric_cell(cell) for cell in next_row):
            return index
    raise TabularParseError("no header row")


__all__ = [
    "SheetNotFound",
    "TabularParseError",
    "detect_encoding",
    "find_header_row",
    "sniff_delimiter",
]
