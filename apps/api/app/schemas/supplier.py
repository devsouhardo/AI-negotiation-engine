"""Typed supplier and supplier-contact API schemas."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from app.models.price_observation import NormalizationStatus, SourceType
from app.models.supplier import ContactSource
from app.schemas.base import DisplayPrice, NulFreeModel

# Longer than any real company name; every form rejects overlong input (docs/e2e-flows.md).
SUPPLIER_NAME_MAX = 200


def _collapse_whitespace(value: object) -> object:
    """Trim a name and collapse inner whitespace, so lists and drafts show it cleanly (#606)."""

    return " ".join(value.split()) if isinstance(value, str) else value


# Collapsed before the length check, so an all-blank name is the usual 422.
SupplierName = Annotated[
    str, BeforeValidator(_collapse_whitespace), Field(min_length=1, max_length=SUPPLIER_NAME_MAX)
]


class SupplierCreate(NulFreeModel):
    """Fields accepted when creating a supplier."""

    model_config = ConfigDict(extra="forbid")

    name: SupplierName
    do_not_cite: bool = True
    notes: str | None = None


class SupplierPatch(NulFreeModel):
    """Fields accepted when updating a supplier."""

    model_config = ConfigDict(extra="forbid")

    name: SupplierName | None = None
    notes: str | None = None
    do_not_cite: bool | None = None


class ContactCreate(NulFreeModel):
    """Fields accepted when creating a supplier contact."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1)
    name: str | None = None
    source: ContactSource = ContactSource.MANUAL

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        """Store email addresses without surrounding whitespace or case variance."""

        if isinstance(value, str):
            return value.strip().lower()
        return value


class ContactOut(BaseModel):
    """Supplier contact returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    supplier_id: UUID
    email: str
    name: str | None
    source: ContactSource
    last_seen_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SupplierOut(BaseModel):
    """Supplier returned by the API, including its contacts."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    name: str
    normalized_name: str
    do_not_cite: bool
    score: Decimal | None
    notes: str | None
    contacts: list[ContactOut] = []
    created_at: datetime
    updated_at: datetime


class Page[PageItemT](BaseModel):
    """Offset-paginated response."""

    items: list[PageItemT]
    total: int
    limit: int
    offset: int


class SupplierListRow(BaseModel):
    """One supplier on the Suppliers list, with what its filters and sorting read."""

    id: UUID
    name: str
    score: Decimal | None
    do_not_cite: bool
    # The score is under the policy minimum; no score is never below it.
    below_minimum: bool
    spend_12m: dict[str, Decimal]
    item_count: int
    contract_count: int
    # The newest contract's reference, when it has one.
    contract_reference: str | None


class SupplierList(BaseModel):
    """Every supplier, biggest spend in the base currency first."""

    items: list[SupplierListRow]
    base_currency: str
    score_minimum: int


class SupplierPricePack(BaseModel):
    """The pack a price was quoted in, and whether a person confirmed its size."""

    id: UUID
    pack_name: str
    units_per_pack: Decimal | None
    confirmed: bool


class SupplierPrice(BaseModel):
    """A supplier's latest price for one item: as quoted, and per base unit once comparable."""

    canonical_item_id: UUID
    item_name: str
    base_unit: str
    observation_id: UUID
    observed_at: datetime
    source_type: SourceType
    # The quote or invoice file the price was read from; None for other sources.
    document_id: UUID | None
    quoted_price: Decimal
    quoted_unit: str
    currency: str
    pack: SupplierPricePack | None
    normalized_unit_price: DisplayPrice | None
    normalization_status: NormalizationStatus
    unresolved_reasons: list[str]
    # Monthly medians of this supplier's normalized prices for the item, oldest first, at most 8.
    trend: list[DisplayPrice]


__all__ = [
    "ContactCreate",
    "ContactOut",
    "Page",
    "SupplierCreate",
    "SupplierList",
    "SupplierListRow",
    "SupplierOut",
    "SupplierPatch",
    "SupplierPrice",
    "SupplierPricePack",
]
