"""Deterministic unit tests for row hashing and cell-normalization helpers."""

from decimal import Decimal
from typing import TYPE_CHECKING

import pytest
from app.services.import_tabular import (
    RowRejectedError,
    _extract_mapped,
    normalize_name,
    parse_tax_included,
    row_hash,
)

if TYPE_CHECKING:
    from app.integrations.tabular import Row

_PO_COLUMN_MAP = {"po_number": "PO Number", "unit_price": "Rate"}


def test_row_hash_ignores_unmapped_columns() -> None:
    row_a: Row = {"PO Number": "PO-1", "Rate": Decimal("48.00"), "Vendor": "Acme"}
    row_b: Row = {"PO Number": "PO-1", "Rate": Decimal("48.00"), "Vendor": "A Different Vendor"}

    hash_a = row_hash("po", _extract_mapped(_PO_COLUMN_MAP, row_a))
    hash_b = row_hash("po", _extract_mapped(_PO_COLUMN_MAP, row_b))

    assert hash_a == hash_b


def test_row_hash_decimal_scale_matters() -> None:
    scaled = row_hash("po", {"unit_price": Decimal("48.00")})
    unscaled = row_hash("po", {"unit_price": Decimal("48.0")})

    assert scaled != unscaled


def test_normalize_name_strips_suffix() -> None:
    assert normalize_name("Apex Packaging Co.") == normalize_name("apex packaging")
    assert normalize_name("Apex Packaging Co.") == "apex packaging"


def test_tax_included_cell_parsing() -> None:
    for truthy in ("Y", "inc", "1"):
        assert parse_tax_included(truthy) is True
    for falsy in ("N", "ex", "0"):
        assert parse_tax_included(falsy) is False

    with pytest.raises(RowRejectedError) as excinfo:
        parse_tax_included("maybe")
    assert excinfo.value.reason == "tax_included value not recognized"
