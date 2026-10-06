"""Typed supplier and supplier-contact API schemas."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from app.models.supplier import ContactSource
from app.schemas.base import NulFreeModel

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


__all__ = [
    "ContactCreate",
    "ContactOut",
    "Page",
    "SupplierCreate",
    "SupplierOut",
    "SupplierPatch",
]
