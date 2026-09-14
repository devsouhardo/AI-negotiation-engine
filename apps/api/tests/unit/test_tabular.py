"""Tests for the CSV/XLSX tabular parser: detection, typing and streaming."""

import tracemalloc
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.integrations.tabular import SheetNotFound, TabularParseError, parse

from tests.fixtures.tabular.gen_big import generate as generate_big_csv

FIXTURES = Path(__file__).parents[1] / "fixtures" / "tabular"
MEMORY_LIMIT_BYTES = 50 * 1024 * 1024


@dataclass
class FakeStorage:
    """A storage double that streams a fixture file from the local disk."""

    root: Path

    def open_stream(self, key: str) -> Iterator[bytes]:
        with (self.root / key).open("rb") as handle:
            while True:
                chunk = handle.read(65536)
                if not chunk:
                    return
                yield chunk


class UndecodableStorage:
    """A storage double whose bytes decode cleanly under neither UTF-8 nor cp1252."""

    def open_stream(self, key: str) -> Iterator[bytes]:
        del key
        yield bytes([0x81, 0x8D, 0x8F, 0x90, 0x9D]) * 4


@pytest.fixture
def storage() -> FakeStorage:
    return FakeStorage(FIXTURES)


@pytest.fixture(scope="session")
def big_csv() -> Path:
    path = FIXTURES / "big_50k.csv"
    generate_big_csv(path)
    return path


def test_netsuite_columns_detected(storage: FakeStorage) -> None:
    parsed = parse(storage, "netsuite_po_export.csv")

    assert parsed.columns == [
        "PO Number",
        "Date",
        "Vendor",
        "Item",
        "Description",
        "Qty",
        "Rate",
        "Amount",
        "Currency",
        "Tax",
    ]


def test_rate_is_decimal_with_scale(storage: FakeStorage) -> None:
    parsed = parse(storage, "netsuite_po_export.csv")

    rate = parsed.sample[0]["Rate"]
    assert rate == Decimal("48.00")
    assert isinstance(rate, Decimal)


def test_date_column_parsed(storage: FakeStorage) -> None:
    parsed = parse(storage, "netsuite_po_export.csv")

    assert parsed.sample[0]["Date"] == date(2026, 8, 3)


def test_utf16_bom_decoded(storage: FakeStorage) -> None:
    parsed = parse(storage, "utf16_bom.csv")

    assert parsed.dialect.encoding == "utf-16"
    vendor = parsed.sample[0]["Vendor"]
    assert isinstance(vendor, str)
    assert "Crestline" in vendor


def test_semicolon_delimiter_and_eu_decimal(storage: FakeStorage) -> None:
    parsed = parse(storage, "semicolon_eu.csv")

    assert parsed.dialect.delimiter == ";"
    assert parsed.sample[0]["Rate"] == Decimal("0.55")


def test_header_after_title_rows_xlsx(storage: FakeStorage) -> None:
    parsed = parse(storage, "title_rows_before_header.xlsx")

    assert parsed.dialect.header_row_index == 3
    assert parsed.columns == ["PO Number", "Date", "Vendor", "Item", "Amount"]


def test_named_sheet_and_unknown_sheet(storage: FakeStorage) -> None:
    parsed = parse(storage, "two_sheets.xlsx", sheet="Invoices")

    assert parsed.sheet_names == ["Invoices", "Summary"]
    assert parsed.columns == ["Invoice Number", "Date", "Customer", "Amount"]

    with pytest.raises(SheetNotFound):
        parse(storage, "two_sheets.xlsx", sheet="Nope")


def test_short_row_padded_and_overflow_captured(storage: FakeStorage) -> None:
    parsed = parse(storage, "netsuite_po_export.csv")

    rows_by_po = {row["PO Number"]: row for row in parsed.rows()}

    short_row = rows_by_po["PO-SHORT"]
    assert short_row["Tax"] is None

    overflow_row = rows_by_po["PO-OVER"]
    assert overflow_row["_extra"] == ["x"]


def test_50k_rows_stream_constant_memory(storage: FakeStorage, big_csv: Path) -> None:
    parsed = parse(storage, big_csv.name)

    tracemalloc.start()
    count = 0
    for _ in parsed.rows():
        count += 1
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert count == 50_000
    assert peak < MEMORY_LIMIT_BYTES


def test_rows_iterator_is_restartable(storage: FakeStorage) -> None:
    parsed = parse(storage, "netsuite_po_export.csv")

    first_call = next(iter(parsed.rows()))
    second_call = next(iter(parsed.rows()))

    assert first_call == second_call


def test_undecodable_raises() -> None:
    with pytest.raises(TabularParseError):
        parse(UndecodableStorage(), "bad.csv")
