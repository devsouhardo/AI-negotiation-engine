"""Deterministic tests for import mapping validation rules."""

from app.models.import_mapping import TaxConvention, Template
from app.services.import_mapping import validate_mapping

_PO_MAPPED = {
    "po_number": "PO #",
    "ordered_at": "Date",
    "supplier_name": "Vendor",
    "description": "Desc",
    "quantity": "Qty",
    "unit_price": "Rate",
}


def test_po_required_targets_missing() -> None:
    validation = validate_mapping(
        Template.PO,
        {"po_number": "PO #"},
        None,
        TaxConvention.EXCLUSIVE,
        currency_default="USD",
    )

    assert validation.ok is False
    assert set(validation.missing_required) == {
        "ordered_at",
        "supplier_name",
        "description",
        "quantity",
        "unit_price",
    }


def test_unknown_target_rejected() -> None:
    validation = validate_mapping(
        Template.ITEM_MASTER,
        {"supplier_name": "Vendor", "description": "Desc", "price_with_vat": "Amount"},
        None,
        TaxConvention.EXCLUSIVE,
    )

    assert validation.unknown_columns == ["price_with_vat"]
    assert validation.ok is False


def test_per_row_requires_tax_included() -> None:
    validation = validate_mapping(
        Template.PO,
        _PO_MAPPED,
        None,
        TaxConvention.PER_ROW,
        currency_default="USD",
    )

    assert validation.ok is False
    assert "tax_included" in validation.missing_required


def test_inclusive_without_rate_warns() -> None:
    validation = validate_mapping(
        Template.PO,
        _PO_MAPPED,
        None,
        TaxConvention.INCLUSIVE,
        currency_default="USD",
    )

    assert validation.ok is True
    assert len(validation.warnings) == 1
    assert "tax_rate" in validation.warnings[0]


def test_currency_default_satisfies_currency() -> None:
    validation = validate_mapping(
        Template.PO,
        _PO_MAPPED,
        None,
        TaxConvention.EXCLUSIVE,
        currency_default="GBP",
    )

    assert validation.ok is True
    assert validation.missing_required == []


def test_column_not_in_document() -> None:
    validation = validate_mapping(
        Template.PO,
        _PO_MAPPED,
        ["PO #", "Date", "Vendor", "Desc", "Qty"],
        TaxConvention.EXCLUSIVE,
        currency_default="USD",
    )

    assert validation.ok is False
    assert "Rate" in validation.unknown_columns


def test_same_column_for_quantity_and_unit_price_is_invalid() -> None:
    """Every imported line would carry its quantity as its unit price (#645)."""

    validation = validate_mapping(
        Template.PO,
        {**_PO_MAPPED, "unit_price": "Qty"},
        None,
        TaxConvention.EXCLUSIVE,
        currency_default="USD",
    )

    assert validation.ok is False
    assert [(c.column, c.targets) for c in validation.conflicts] == [
        ("Qty", ["quantity", "unit_price"])
    ]


def test_text_targets_may_share_a_column() -> None:
    validation = validate_mapping(
        Template.PO,
        {**_PO_MAPPED, "supplier_sku": "Desc"},
        None,
        TaxConvention.EXCLUSIVE,
        currency_default="USD",
    )

    assert validation.ok is True
    assert validation.conflicts == []


def test_validation_lists_every_target_with_label_and_requirement() -> None:
    validation = validate_mapping(Template.PO, {}, None, TaxConvention.INCLUSIVE)

    by_key = {target.key: target for target in validation.targets}
    assert set(by_key) == {
        "po_number",
        "ordered_at",
        "supplier_name",
        "description",
        "quantity",
        "unit_price",
        "supplier_sku",
        "currency",
        "tax_included",
        "tax_rate",
        "site",
    }
    assert by_key["po_number"].required is True
    assert by_key["supplier_sku"].required is False
    assert by_key["tax_rate"].required is False
    assert by_key["supplier_sku"].label == "Supplier SKU"
    assert by_key["tax_rate"].label == "Tax rate"
    required_flags = [target.required for target in validation.targets]
    assert required_flags == sorted(required_flags, reverse=True)
