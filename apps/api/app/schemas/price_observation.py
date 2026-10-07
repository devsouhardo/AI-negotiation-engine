"""Typed price-observation API schemas."""

import re
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.price_observation import NormalizationStatus, SourceType
from app.schemas.base import DisplayPrice, Numeric7_4, Numeric18_6

Incoterm = Literal["EXW", "FCA", "CPT", "CIP", "DAP", "DPU", "DDP", "FAS", "FOB", "CFR", "CIF"]


class PriceObservationCreate(BaseModel):
    """Fields accepted when recording an observed supplier price."""

    model_config = ConfigDict(extra="forbid")

    canonical_item_id: UUID
    supplier_id: UUID
    source_type: SourceType
    source_id: UUID
    observed_at: datetime
    quoted_price: Numeric18_6 = Field(gt=0)
    quoted_unit: str = Field(min_length=1)
    item_pack_id: UUID | None = None
    quantity: Numeric18_6 | None = Field(default=None, gt=0)
    currency: str = Field(min_length=3, max_length=3)
    tax_included: bool | None = None
    tax_rate: Numeric7_4 | None = Field(default=None, ge=0, le=1)
    freight_amount: Numeric18_6 | None = None
    incoterm: Incoterm | None = None
    payment_terms: str | None = None
    site_id: UUID | None = None

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        """Store ISO currency codes as uppercase three-letter values."""

        if isinstance(value, str):
            normalized = value.upper()
            if not re.fullmatch(r"[A-Z]{3}", normalized):
                raise ValueError("currency must contain exactly three letters")
            return normalized
        return value


class PriceObservationOut(BaseModel):
    """A persisted price observation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    # NULL until item matching links an imported row's catalog item (#672, #673).
    canonical_item_id: UUID | None
    supplier_id: UUID
    source_type: SourceType
    source_id: UUID
    observed_at: datetime
    quoted_price: Decimal
    quoted_unit: str
    item_pack_id: UUID | None
    quantity: Decimal | None
    currency: str
    tax_included: bool | None
    tax_rate: Decimal | None
    freight_amount: Decimal | None
    incoterm: str | None
    payment_terms: str | None
    site_id: UUID | None
    normalized_unit_price: DisplayPrice | None
    normalization_status: NormalizationStatus
    normalization_detail: dict[str, object]
    created_at: datetime
    updated_at: datetime


class PriceObservationPage(BaseModel):
    """Offset-paginated observations."""

    items: list[PriceObservationOut]
    total: int
    limit: int
    offset: int


__all__ = [
    "Incoterm",
    "PriceObservationCreate",
    "PriceObservationOut",
    "PriceObservationPage",
]
