"""Typed RFQ and RFQ-line API schemas."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.rfq import RfqStatus
from app.schemas.base import NulFreeModel


class RfqLineCreate(NulFreeModel):
    """Fields accepted when adding a line to an RFQ."""

    model_config = ConfigDict(extra="forbid")

    line_no: int = Field(gt=0)
    canonical_item_id: UUID
    quantity: Decimal = Field(gt=0)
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


__all__ = [
    "RfqCreate",
    "RfqLineCreate",
    "RfqLineOut",
    "RfqOut",
    "RfqPage",
]
