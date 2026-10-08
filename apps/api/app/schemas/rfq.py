"""Typed RFQ and RFQ-line API schemas."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.rfq import RfqStatus
from app.schemas.base import Int32, NulFreeModel, Numeric18_6


class RfqLineCreate(NulFreeModel):
    """Fields accepted when adding a line to an RFQ."""

    model_config = ConfigDict(extra="forbid")

    line_no: Int32 = Field(gt=0)
    canonical_item_id: UUID
    quantity: Numeric18_6 = Field(gt=0)
    unit: str = Field(min_length=1)
    site_id: UUID | None = None


class RfqCreate(NulFreeModel):
    """Fields accepted when creating an RFQ."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    purchase_request_id: UUID | None = None
    due_at: date | None = None
    lines: list[RfqLineCreate] = Field(default_factory=list)


class RfqLineOut(BaseModel):
    """A persisted RFQ line."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    rfq_id: UUID
    line_no: int
    canonical_item_id: UUID
    quantity: Decimal
    unit: str
    site_id: UUID | None
    created_at: datetime
    updated_at: datetime


class RfqOut(BaseModel):
    """A persisted RFQ with all of its lines."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    purchase_request_id: UUID | None
    title: str
    status: RfqStatus
    due_at: date | None
    sent_at: datetime | None
    lines: list[RfqLineOut]
    created_at: datetime
    updated_at: datetime


class RfqPage(BaseModel):
    """A bounded RFQ listing."""

    items: list[RfqOut]
    total: int
    limit: int
    offset: int


class RfqFromPurchaseRequestCreate(NulFreeModel):
    """Fields accepted when turning a purchase request into an RFQ."""

    model_config = ConfigDict(extra="forbid")

    supplier_ids: list[UUID] = Field(default_factory=list)
    needed_by: date | None = None
    notes: str | None = None


class RfqDraftOut(BaseModel):
    """One supplier draft, with its ``mailto:`` recomputed at read time."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    tenant_id: UUID
    rfq_id: UUID
    supplier_id: UUID
    to: str
    subject: str
    body: str
    mailto_url: str | None
    status: str
    created_at: datetime


__all__ = [
    "RfqCreate",
    "RfqDraftOut",
    "RfqFromPurchaseRequestCreate",
    "RfqLineCreate",
    "RfqLineOut",
    "RfqOut",
    "RfqPage",
]
