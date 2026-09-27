"""Schemas for structured contract-constraint values."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PaymentTermsValue(BaseModel):
    """Payment terms clause value as stored in a contract constraint.

    ``discount_pct`` and ``discount_days`` are optional together: a clause
    with no early-payment discount carries neither.
    """

    model_config = ConfigDict(extra="forbid")

    net_days: int = Field(ge=0)
    discount_pct: Decimal | None = Field(default=None, gt=0, le=100)
    discount_days: int | None = Field(default=None, ge=0)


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


__all__ = ["PaymentTermsValue", "PriceAdjustmentValue"]
