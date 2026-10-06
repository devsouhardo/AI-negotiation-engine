"""Typed invoice and invoice-line API schemas."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import LineType
from app.schemas.base import Numeric7_4, Numeric18_6


class InvoiceLineCreate(BaseModel):
    """Fields accepted for one inline invoice line."""

    model_config = ConfigDict(extra="forbid")

    line_no: int
    catalog_item_id: UUID | None = None
    description: str = Field(min_length=1)
    quantity: Numeric18_6 = Field(gt=0)
    unit: str = Field(min_length=1)
    unit_price: Numeric18_6
    line_type: LineType = LineType.GOODS
    tax_included: bool | None = None
    tax_rate: Numeric7_4 | None = Field(default=None, ge=0, le=1)
    site_id: UUID | None = None

    @model_validator(mode="after")
    def validate_sign(self) -> "InvoiceLineCreate":
        """Mirror the database sign convention for classified lines."""

        if self.line_type == LineType.DISCOUNT and self.unit_price > 0:
            raise ValueError("discount lines must have a unit_price less than or equal to zero")
        if self.line_type != LineType.DISCOUNT and self.unit_price < 0:
            raise ValueError(
                "non-discount lines must have a unit_price greater than or equal to zero"
            )
        return self


class InvoiceCreate(BaseModel):
    """Fields accepted when creating an invoice and its inline lines."""

    model_config = ConfigDict(extra="forbid")

    supplier_id: UUID
    invoice_number: str = Field(min_length=1)
    issued_at: date
    paid_at: date | None = None
    currency: str = Field(min_length=3, max_length=3)
    document_id: UUID | None = None
    lines: list[InvoiceLineCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_paid_at(self) -> "InvoiceCreate":
        """Reject payment dates that precede the invoice date."""

        if self.paid_at is not None and self.paid_at < self.issued_at:
            raise ValueError("paid_at cannot be earlier than issued_at")
        return self


class InvoicePatch(BaseModel):
    """The only invoice field that can be changed after creation."""

    model_config = ConfigDict(extra="forbid")

    paid_at: date | None = None


class InvoiceLineOut(BaseModel):
    """Invoice line returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    invoice_id: UUID
    line_no: int
    catalog_item_id: UUID | None
    description: str
    quantity: Decimal
    unit: str
    unit_price: Decimal
    line_type: LineType
    tax_included: bool | None
    tax_rate: Decimal | None
    site_id: UUID | None
    created_at: datetime
    updated_at: datetime


class InvoiceOut(BaseModel):
    """Invoice returned by the API, including its lines."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    supplier_id: UUID
    invoice_number: str
    issued_at: date
    paid_at: date | None
    currency: str
    document_id: UUID | None
    lines: list[InvoiceLineOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class InvoicePage(BaseModel):
    """Offset-paginated invoice listing."""

    items: list[InvoiceOut]
    total: int
    limit: int
    offset: int


__all__ = [
    "InvoiceCreate",
    "InvoiceLineCreate",
    "InvoiceLineOut",
    "InvoiceOut",
    "InvoicePage",
    "InvoicePatch",
]
