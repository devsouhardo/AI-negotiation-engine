"""Typed response schemas for canonical-item price history."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.price_observation import NormalizationStatus, SourceType
from app.schemas.base import DisplayPrice


class PriceHistorySupplier(BaseModel):
    """Supplier identity included with an observation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class PriceHistoryPack(BaseModel):
    """Pack relationship included with an observation when one exists."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    pack_name: str
    units_per_pack: Decimal | None
    confirmed: bool


class PriceHistorySite(BaseModel):
    """Site identity included with an observation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    country: str
    is_default: bool


class PriceHistoryObservation(BaseModel):
    """One observed price, including deterministic normalization state."""

    id: UUID
    observed_at: datetime
    supplier: PriceHistorySupplier
    source_type: SourceType
    source_ref: UUID
    quoted_price: Decimal
    quoted_unit: str
    pack: PriceHistoryPack | None
    currency: str
    tax_included: bool | None
    incoterm: str | None
    site: PriceHistorySite | None
    normalized_unit_price: DisplayPrice | None
    normalization_status: NormalizationStatus
    confidence: None = None
    unresolved_reasons: list[str]


class PriceHistoryMonth(BaseModel):
    """One SQL-computed calendar-month price summary."""

    month: date
    min: DisplayPrice
    median: DisplayPrice
    count: int


class PriceHistory(BaseModel):
    """Paginated observations and the un-smoothed monthly normalized series."""

    observations: list[PriceHistoryObservation]
    total: int
    limit: int
    offset: int
    monthly: list[PriceHistoryMonth]
    baseline: None = None


__all__ = [
    "PriceHistory",
    "PriceHistoryMonth",
    "PriceHistoryObservation",
    "PriceHistoryPack",
    "PriceHistorySite",
    "PriceHistorySupplier",
]
