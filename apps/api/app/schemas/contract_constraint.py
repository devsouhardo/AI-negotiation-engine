"""Schemas for structured contract-constraint values."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PriceAdjustmentValue(BaseModel):
    """Annual price-adjustment cap as stored in a contract constraint.

    Contract extraction expresses percentages in percentage points, so a 3%
    cap is represented as ``Decimal("3")`` rather than a binary float or a
    fraction.  This model is intentionally strict because the JSONB value is
    consumed by deterministic price rules.
    """

    model_config = ConfigDict(extra="forbid")

    max_pct: Decimal = Field(ge=0, le=100)
    basis: Literal["annual"]
    index: str | None = None


__all__ = ["PriceAdjustmentValue"]
