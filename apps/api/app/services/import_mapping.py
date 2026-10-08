"""Deterministic validation rules for saved import column mappings.

A mapping is checked structurally against its template's targets, and
optionally against a document's detected columns.  This module never touches
the database or the model layer that stores a mapping: it only decides
whether one is valid, so the same rules run identically for a fresh
``POST /import-mappings`` and for ``POST /import-mappings/validate``.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from app.models.import_mapping import TaxConvention, Template
from app.schemas.import_mapping import ColumnConflict, MappingTarget, MappingValidation

_INCLUSIVE_WARNING = (
    "inclusive prices need tax_rate to compute ex-tax; rows will normalize as unresolved"
)
_SITE_WARNING = "site is unmapped; rows will use the tenant's default site"

# Targets parsed as a number, date, currency or flag. One source column feeding two of
# them (say quantity and unit_price) imports a wrong price into the ledger (#645);
# text targets such as description and supplier_sku may share a column.
VALUE_TARGETS = frozenset(
    {
        "quantity",
        "unit_price",
        "tax_rate",
        "tax_included",
        "currency",
        "ordered_at",
        "issued_at",
        "paid_at",
        "units_per_pack",
    }
)


@dataclass(frozen=True)
class TargetSpec:
    """The column targets one template accepts, split by requirement."""

    required: frozenset[str]
    optional: frozenset[str]

    @property
    def all(self) -> frozenset[str]:
        return self.required | self.optional


TARGETS: dict[Template, TargetSpec] = {
    Template.PO: TargetSpec(
        required=frozenset(
            {"po_number", "ordered_at", "supplier_name", "description", "quantity", "unit_price"}
        ),
        optional=frozenset({"supplier_sku", "currency", "tax_included", "tax_rate", "site"}),
    ),
    Template.INVOICE: TargetSpec(
        required=frozenset(
            {
                "invoice_number",
                "issued_at",
                "supplier_name",
                "description",
                "quantity",
                "unit_price",
            }
        ),
        optional=frozenset(
            {"supplier_sku", "currency", "tax_included", "tax_rate", "paid_at", "site"}
        ),
    ),
    Template.ITEM_MASTER: TargetSpec(
        required=frozenset({"supplier_name", "description"}),
        optional=frozenset({"supplier_sku", "pack_name", "units_per_pack", "base_unit"}),
    ),
}


TARGET_LABELS: dict[str, str] = {
    "po_number": "PO number",
    "invoice_number": "Invoice number",
    "ordered_at": "Order date",
    "issued_at": "Issue date",
    "paid_at": "Paid date",
    "supplier_name": "Supplier name",
    "supplier_sku": "Supplier SKU",
    "description": "Description",
    "quantity": "Quantity",
    "unit_price": "Unit price",
    "currency": "Currency",
    "tax_included": "Tax included",
    "tax_rate": "Tax rate",
    "site": "Site",
    "pack_name": "Pack name",
    "units_per_pack": "Units per pack",
    "base_unit": "Base unit",
}


def template_targets(template: Template) -> list[MappingTarget]:
    """Every target of a template, required first, each group sorted by key."""

    spec = TARGETS[template]
    return [
        MappingTarget(key=key, label=TARGET_LABELS.get(key, key), required=required)
        for required, keys in ((True, spec.required), (False, spec.optional))
        for key in sorted(keys)
    ]


def validate_mapping(  # noqa: PLR0913 -- each parameter is a distinct rule input the issue names
    template: Template,
    column_map: Mapping[str, str],
    detected_columns: Sequence[str] | None,
    tax_convention: TaxConvention,
    *,
    currency_default: str | None = None,
    site_default: UUID | None = None,
    single_site: bool = True,
) -> MappingValidation:
    """Check a column mapping against its template's targets and tax rules.

    ``detected_columns`` is ``None`` for a structural-only check (no document
    to compare against) and the parsed column list when validating against
    one.  Rules run in the order the issue specifies so ``missing_required``
    and ``unknown_columns`` fill in a stable, predictable sequence.
    """

    spec = TARGETS[template]
    detected = set(detected_columns) if detected_columns is not None else None

    unknown_columns: list[str] = []
    for key, value in column_map.items():
        if key not in spec.all:
            unknown_columns.append(key)
        elif detected is not None and value not in detected:
            unknown_columns.append(value)

    missing_required = [target for target in spec.required if target not in column_map]

    if (
        tax_convention == TaxConvention.PER_ROW
        and "tax_included" not in column_map
        and "tax_included" not in missing_required
    ):
        missing_required.append("tax_included")

    warnings: list[str] = []
    if tax_convention == TaxConvention.INCLUSIVE and "tax_rate" not in column_map:
        warnings.append(_INCLUSIVE_WARNING)

    if (
        "currency" in spec.all
        and "currency" not in column_map
        and currency_default is None
        and "currency" not in missing_required
    ):
        missing_required.append("currency")

    if "site" in spec.all and "site" not in column_map and site_default is None and not single_site:
        warnings.append(_SITE_WARNING)

    targets_by_column: dict[str, list[str]] = {}
    for target, column in column_map.items():
        if target in VALUE_TARGETS:
            targets_by_column.setdefault(column, []).append(target)
    conflicts = [
        ColumnConflict(column=column, targets=sorted(targets))
        for column, targets in targets_by_column.items()
        if len(targets) > 1
    ]

    ok = not missing_required and not unknown_columns and not conflicts
    return MappingValidation(
        ok=ok,
        missing_required=missing_required,
        unknown_columns=unknown_columns,
        conflicts=conflicts,
        warnings=warnings,
        targets=template_targets(template),
    )


__all__ = [
    "TARGETS",
    "TARGET_LABELS",
    "VALUE_TARGETS",
    "TargetSpec",
    "template_targets",
    "validate_mapping",
]
