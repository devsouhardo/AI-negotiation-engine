"""Stream CSV and XLSX files from storage into typed rows.

Encoding, delimiter and header row are detected once from a bounded sample;
row values are typed as ``Decimal``, ``date``, ``str`` or ``None`` so
downstream money and quantity math stays exact.
"""

import codecs
import csv
import io
import itertools
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from re import Match
from typing import Protocol, cast

import openpyxl

from app.integrations.tabular_detect import (
    SheetNotFound,
    TabularParseError,
    detect_encoding,
    find_header_row,
    sniff_delimiter,
)

HEAD_LIMIT = 64 * 1024
SAMPLE_SIZE = 20
_XLSX_HEAD_ROWS = 200

Cell = str | Decimal | date | None
Row = dict[str, Cell | list[str]]


class HasOpenStream(Protocol):
    """Minimal storage capability the parser needs: a chunked byte reader."""

    def open_stream(self, key: str) -> Iterator[bytes]: ...


@dataclass(frozen=True)
class Dialect:
    """The detected shape of a tabular file."""

    encoding: str
    delimiter: str
    header_row_index: int


@dataclass(frozen=True)
class Parsed:
    """The result of parsing one tabular file: columns, a sample and a stream."""

    columns: list[str]
    sample: list[Row]
    rows: Callable[[], Iterator[Row]]
    sheet_names: list[str]
    dialect: Dialect


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SLASH_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_THOUSANDS_STD = re.compile(r"^-?\d{1,3}(,\d{3})*(\.\d+)?$")
_PLAIN_STD = re.compile(r"^-?\d+(\.\d+)?$")
_THOUSANDS_EU = re.compile(r"^-?\d{1,3}(\.\d{3})*(,\d+)?$")
_PLAIN_EU = re.compile(r"^-?\d+(,\d+)?$")


def _read_head(storage: HasOpenStream, key: str, limit: int) -> tuple[bytes, bool]:
    buffer = bytearray()
    truncated = False
    for chunk in storage.open_stream(key):
        buffer.extend(chunk)
        if len(buffer) >= limit:
            truncated = True
            break
    return bytes(buffer), truncated


def _decode_head(data: bytes, encoding: str, *, truncated: bool) -> str:
    errors = "replace" if truncated else "strict"
    try:
        return data.decode(encoding, errors=errors)
    except UnicodeDecodeError as exc:
        raise TabularParseError("undecodable bytes") from exc


def _iter_decoded_lines(chunks: Iterator[bytes], encoding: str) -> Iterator[str]:
    decoder = codecs.getincrementaldecoder(encoding)(errors="strict")
    buffer = ""
    try:
        for chunk in chunks:
            buffer += decoder.decode(chunk)
            while True:
                newline_index = buffer.find("\n")
                if newline_index == -1:
                    break
                line, buffer = buffer[:newline_index], buffer[newline_index + 1 :]
                yield line.rstrip("\r")
        buffer += decoder.decode(b"", final=True)
    except UnicodeDecodeError as exc:
        raise TabularParseError("undecodable bytes") from exc
    if buffer:
        yield buffer.rstrip("\r")


def _build_columns(raw_header: Sequence[object]) -> list[str]:
    counts: dict[str, int] = {}
    columns: list[str] = []
    for index, cell in enumerate(raw_header):
        name = str(cell).strip() if cell is not None else ""
        if not name:
            name = f"col_{index}"
        counts[name] = counts.get(name, 0) + 1
        if counts[name] > 1:
            name = f"{name}_{counts[name]}"
        columns.append(name)
    return columns


def _parse_slash_date(value: str, fmt: str) -> date | None:
    match = _SLASH_DATE.match(value)
    if match is None:
        return None
    first, second, year = (int(group) for group in match.groups())
    month, day = (first, second) if fmt == "MDY" else (second, first)
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _detect_date_formats(
    columns: Sequence[str], sample_raw: Sequence[Sequence[str]]
) -> dict[str, str]:
    formats: dict[str, str] = {}
    for column_index, column in enumerate(columns):
        values = [
            raw[column_index].strip()
            for raw in sample_raw
            if column_index < len(raw) and raw[column_index].strip()
        ]
        slash_values = [value for value in values if _SLASH_DATE.match(value)]
        if not slash_values or len(slash_values) != len(values):
            continue
        mdy_ok = all(_parse_slash_date(value, "MDY") is not None for value in slash_values)
        dmy_ok = all(_parse_slash_date(value, "DMY") is not None for value in slash_values)
        if mdy_ok and not dmy_ok:
            formats[column] = "MDY"
        elif dmy_ok and not mdy_ok:
            formats[column] = "DMY"
    return formats


def _normalized_decimal_text(value: str, *, eu_decimal: bool) -> str | None:
    if eu_decimal:
        if _THOUSANDS_EU.match(value):
            return value.replace(".", "").replace(",", ".")
        if _PLAIN_EU.match(value):
            return value.replace(",", ".")
        return None
    if _THOUSANDS_STD.match(value):
        return value.replace(",", "")
    if _PLAIN_STD.match(value):
        return value
    return None


def _type_decimal(value: str, *, eu_decimal: bool) -> Decimal | None:
    normalized = _normalized_decimal_text(value, eu_decimal=eu_decimal)
    if normalized is None:
        return None
    try:
        return Decimal(normalized)
    except InvalidOperation:
        return None


def _type_cell(text: str, *, eu_decimal: bool, date_format: str | None) -> Cell:
    value = text.strip()
    if not value:
        return None
    if _ISO_DATE.match(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    slash_match: Match[str] | None = _SLASH_DATE.match(value)
    if slash_match is not None and date_format is not None:
        parsed_date = _parse_slash_date(value, date_format)
        if parsed_date is not None:
            return parsed_date
    decimal_value = _type_decimal(value, eu_decimal=eu_decimal)
    if decimal_value is not None:
        return decimal_value
    return value


def _type_csv_row(
    columns: Sequence[str],
    raw: Sequence[str],
    *,
    eu_decimal: bool,
    date_formats: dict[str, str],
) -> Row:
    row: Row = {}
    for index, column in enumerate(columns):
        text = raw[index] if index < len(raw) else ""
        row[column] = _type_cell(text, eu_decimal=eu_decimal, date_format=date_formats.get(column))
    if len(raw) > len(columns):
        row["_extra"] = list(raw[len(columns) :])
    return row


def _type_xlsx_cell(value: object) -> Cell:  # noqa: PLR0911
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return str(value)


def _type_xlsx_row(columns: Sequence[str], raw: Sequence[object]) -> Row:
    row: Row = {}
    for index, column in enumerate(columns):
        value = raw[index] if index < len(raw) else None
        row[column] = _type_xlsx_cell(value)
    if len(raw) > len(columns):
        row["_extra"] = ["" if cell is None else str(cell) for cell in raw[len(columns) :]]
    return row


def _parse_csv(storage: HasOpenStream, key: str) -> Parsed:
    head_bytes, truncated = _read_head(storage, key, HEAD_LIMIT)
    encoding = detect_encoding(head_bytes)
    head_text = _decode_head(head_bytes, encoding, truncated=truncated)
    lines = head_text.splitlines()
    if truncated and lines:
        lines = lines[:-1]
    delimiter = sniff_delimiter("\n".join(lines))
    raw_rows = list(csv.reader(lines, delimiter=delimiter))
    header_index = find_header_row(cast("Sequence[Sequence[object]]", raw_rows))
    columns = _build_columns(raw_rows[header_index])
    eu_decimal = delimiter == ";"
    data_raw = raw_rows[header_index + 1 : header_index + 1 + SAMPLE_SIZE]
    date_formats = _detect_date_formats(columns, data_raw)
    sample = [
        _type_csv_row(columns, raw, eu_decimal=eu_decimal, date_formats=date_formats)
        for raw in data_raw
    ]

    def rows() -> Iterator[Row]:
        lines_iter = _iter_decoded_lines(storage.open_stream(key), encoding)
        reader = csv.reader(lines_iter, delimiter=delimiter)
        for index, raw in enumerate(reader):
            if index <= header_index:
                continue
            yield _type_csv_row(columns, raw, eu_decimal=eu_decimal, date_formats=date_formats)

    return Parsed(
        columns=columns,
        sample=sample,
        rows=rows,
        sheet_names=[],
        dialect=Dialect(encoding=encoding, delimiter=delimiter, header_row_index=header_index),
    )


def _parse_xlsx(storage: HasOpenStream, key: str, sheet: str | None) -> Parsed:
    data = b"".join(storage.open_stream(key))
    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        sheet_names = list(workbook.sheetnames)
        sheet_name = sheet if sheet is not None else sheet_names[0]
        if sheet_name not in sheet_names:
            raise SheetNotFound(f"sheet not found: {sheet_name}")
        worksheet = workbook[sheet_name]
        head_rows = itertools.islice(worksheet.iter_rows(values_only=True), _XLSX_HEAD_ROWS)
        raw_rows = [list(row) for row in head_rows]
    finally:
        workbook.close()

    header_index = find_header_row(raw_rows)
    columns = _build_columns(raw_rows[header_index])
    data_raw = raw_rows[header_index + 1 : header_index + 1 + SAMPLE_SIZE]
    sample = [_type_xlsx_row(columns, raw) for raw in data_raw]

    def rows() -> Iterator[Row]:
        row_data = b"".join(storage.open_stream(key))
        row_workbook = openpyxl.load_workbook(io.BytesIO(row_data), read_only=True, data_only=True)
        try:
            row_worksheet = row_workbook[sheet_name]
            for index, raw in enumerate(row_worksheet.iter_rows(values_only=True)):
                if index <= header_index:
                    continue
                yield _type_xlsx_row(columns, list(raw))
        finally:
            row_workbook.close()

    return Parsed(
        columns=columns,
        sample=sample,
        rows=rows,
        sheet_names=sheet_names,
        dialect=Dialect(encoding="utf-8", delimiter="", header_row_index=header_index),
    )


def parse(storage: HasOpenStream, key: str, sheet: str | None = None) -> Parsed:
    """Parse a CSV or XLSX object in ``storage`` into a streaming, typed result."""

    if key.lower().endswith((".xlsx", ".xlsm")):
        return _parse_xlsx(storage, key, sheet)
    return _parse_csv(storage, key)


__all__ = [
    "Cell",
    "Dialect",
    "HasOpenStream",
    "Parsed",
    "Row",
    "SheetNotFound",
    "TabularParseError",
    "parse",
]
