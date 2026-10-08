"""Typed supplier-quote and quote-line API schemas."""

import re
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import LineType
from app.models.quote import Incoterm, QuoteStatus
from app.schemas.base import Int32, Numeric4_3, Numeric7_4, Numeric18_6

_CURRENCY_PATTERN = re.compile(r"[A-Z]{3}")


def _normalize_currency(value: object) -> object:
    if isinstance(value, str):
        normalized = value.upper()
        if not _CURRENCY_PATTERN.fullmatch(normalized):
            raise ValueError("currency must contain exactly three letters")
        return normalized
    return value


class EvidenceOffsets(BaseModel):
    """Character offsets of the quoted evidence span within the source document."""

    model_config = ConfigDict(extra="forbid")

    start: Int32 = Field(ge=0)
    end: Int32 = Field(ge=0)


class QuoteLineCreate(BaseModel):
    """Fields accepted when adding a line to a supplier quote."""

    model_config = ConfigDict(extra="forbid")

    line_no: Int32 = Field(gt=0)
    line_type: LineType
    rfq_line_id: UUID | None = None

    supplier_description: str = Field(min_length=1)
    supplier_sku: str | None = None
    catalog_item_id: UUID | None = None
    canonical_item_id: UUID | None = None

    quoted_price: Numeric18_6
    quoted_unit: str = Field(min_length=1)
    pack_name: str | None = None
    pack_qty_claimed: Numeric18_6 | None = None
    item_pack_id: UUID | None = None

    quantity: Numeric18_6 | None = None
    min_quantity: Numeric18_6 | None = None

    currency: str = Field(min_length=3, max_length=3)
    tax_included: bool | None = None
    tax_rate: Numeric7_4 | None = Field(default=None, ge=0, le=1)

    freight_amount: Numeric18_6 | None = None
    discount_amount: Numeric18_6 | None = None
    discount_pct: Numeric7_4 | None = Field(default=None, ge=0, le=1)

    incoterm: Incoterm | None = None
    payment_terms: str | None = None
    site_id: UUID | None = None
    effective_date: date | None = None

    evidence_document_id: UUID | None = None
    evidence_page: int | None = Field(default=None, gt=0)
    evidence_span: str | None = None
    evidence_offsets: EvidenceOffsets | None = None
    extraction_confidence: Numeric4_3 | None = Field(default=None, ge=0, le=1)

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        return _normalize_currency(value)

    @model_validator(mode="after")
    def goods_price_is_positive(self) -> "QuoteLineCreate":
        """A goods line is priced above zero, as extraction requires; discounts may be negative."""

        if self.line_type == LineType.GOODS and self.quoted_price <= 0:
            raise ValueError("a goods line must have a quoted_price greater than zero")
        return self


class QuoteCreate(BaseModel):
    """Fields accepted when creating a supplier quote."""

    model_config = ConfigDict(extra="forbid")

    supplier_id: UUID
    rfq_id: UUID | None = None
    document_id: UUID | None = None
    reference: str | None = None
    quoted_at: date
    valid_until: date | None = None
    currency: str = Field(min_length=3, max_length=3)
    lines: list[QuoteLineCreate] = Field(default_factory=list)

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        return _normalize_currency(value)


class QuotePatch(BaseModel):
    """The only field a PATCH may change: status is set here, never sent_at."""

    model_config = ConfigDict(extra="forbid")

    status: QuoteStatus


class QuoteLineOut(BaseModel):
    """A persisted quote line, with every field stored exactly as written."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    supplier_quote_id: UUID
    rfq_line_id: UUID | None
    line_no: int
    line_type: LineType

    supplier_description: str
    supplier_sku: str | None
    catalog_item_id: UUID | None
    canonical_item_id: UUID | None

    quoted_price: Decimal
    quoted_unit: str
    pack_name: str | None
    pack_qty_claimed: Decimal | None
    item_pack_id: UUID | None

    quantity: Decimal | None
    min_quantity: Decimal | None

    currency: str
    tax_included: bool | None
    tax_rate: Decimal | None

    freight_amount: Decimal | None
    discount_amount: Decimal | None
    discount_pct: Decimal | None

    incoterm: Incoterm | None
    payment_terms: str | None
    site_id: UUID | None
    effective_date: date | None

    evidence_document_id: UUID | None
    evidence_page: int | None
    evidence_span: str | None
    evidence_offsets: dict[str, object] | None
    extraction_confidence: Decimal | None

    created_at: datetime
    updated_at: datetime


class QuoteOut(BaseModel):
    """A persisted supplier quote with all of its lines."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    rfq_id: UUID | None
    supplier_id: UUID
    document_id: UUID | None
    reference: str | None
    quoted_at: date
    valid_until: date | None
    currency: str
    status: QuoteStatus
    lines: list[QuoteLineOut]
    created_at: datetime
    updated_at: datetime


class QuotePage(BaseModel):
    """A bounded supplier-quote listing."""

    items: list[QuoteOut]
    total: int
    limit: int
    offset: int


__all__ = [
    "EvidenceOffsets",
    "QuoteCreate",
    "QuoteLineCreate",
    "QuoteLineOut",
    "QuoteOut",
    "QuotePage",
    "QuotePatch",
]
