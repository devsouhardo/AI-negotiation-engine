"""Typed purchase request and purchase order API schemas."""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.purchase import PurchaseRequestStatus


class PurchaseRequestLineCreate(BaseModel):
    """A requested line accepted during purchase-request creation."""

    model_config = ConfigDict(extra="forbid")

    canonical_item_id: UUID | None = None
    description: str = Field(min_length=1)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    unit: str = Field(min_length=1)
    site_id: UUID | None = None


class PurchaseRequestCreate(BaseModel):
    """Fields accepted when creating a purchase request."""

    model_config = ConfigDict(extra="forbid")

    needed_by: date | None = None
    notes: str | None = None
    lines: list[PurchaseRequestLineCreate] = Field(min_length=1)


class PurchaseRequestPatch(BaseModel):
    """The only mutable purchase-request field exposed by this issue."""

    model_config = ConfigDict(extra="forbid")

    status: Literal[
        PurchaseRequestStatus.DRAFT,
        PurchaseRequestStatus.OPEN,
        PurchaseRequestStatus.CLOSED,
        PurchaseRequestStatus.CANCELLED,
    ]


class PurchaseRequestLineOut(BaseModel):
    """A persisted purchase-request line."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    purchase_request_id: UUID
    line_no: int
    canonical_item_id: UUID | None
    description: str
    quantity: Decimal
    unit: str
    site_id: UUID | None
    created_at: datetime
    updated_at: datetime


class PurchaseRequestOut(BaseModel):
    """A persisted purchase request including its lines."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    requester_user_id: UUID
    needed_by: date | None
    notes: str | None
    status: PurchaseRequestStatus
    lines: list[PurchaseRequestLineOut]
    created_at: datetime
    updated_at: datetime


class PurchaseOrderLineCreate(BaseModel):
    """A priced line accepted during purchase-order creation."""

    model_config = ConfigDict(extra="forbid")

    catalog_item_id: UUID | None = None
    description: str = Field(min_length=1)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    unit: str = Field(min_length=1)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    tax_included: bool | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=1, max_digits=7, decimal_places=4)
    site_id: UUID | None = None


class PurchaseOrderCreate(BaseModel):
    """Fields accepted when creating a purchase order."""

    model_config = ConfigDict(extra="forbid")

    supplier_id: UUID
    po_number: str = Field(min_length=1)
    ordered_at: date
    currency: str = Field(min_length=3, max_length=3)
    site_id: UUID | None = None
    lines: list[PurchaseOrderLineCreate] = Field(min_length=1)

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.upper()
            if not re.fullmatch(r"[A-Z]{3}", normalized):
                raise ValueError("currency must contain exactly three letters")
            return normalized
        return value


class PurchaseOrderLineOut(BaseModel):
    """A persisted purchase-order line."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    purchase_order_id: UUID
    line_no: int
    catalog_item_id: UUID | None
    description: str
    quantity: Decimal
    unit: str
    unit_price: Decimal
    tax_included: bool | None
    tax_rate: Decimal | None
    site_id: UUID | None
    created_at: datetime
    updated_at: datetime


class PurchaseOrderOut(BaseModel):
    """A persisted purchase order including its lines."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    supplier_id: UUID
    po_number: str
    ordered_at: date
    currency: str
    site_id: UUID | None
    source_hash: str
    lines: list[PurchaseOrderLineOut]
    created_at: datetime
    updated_at: datetime


__all__ = [
    "PurchaseOrderCreate",
    "PurchaseOrderLineCreate",
    "PurchaseOrderLineOut",
    "PurchaseOrderOut",
    "PurchaseRequestCreate",
    "PurchaseRequestLineCreate",
    "PurchaseRequestLineOut",
    "PurchaseRequestOut",
    "PurchaseRequestPatch",
]
