"""Typed request and response schemas for negotiation policy limits."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.base import Numeric5_2, Numeric18_6


class AutonomyOptionRead(BaseModel):
    """One autonomy level as the policy screen offers it (#260)."""

    level: int
    label: str
    enabled: bool
    reason: str | None


class NegotiationPolicyRead(BaseModel):
    """Negotiation policy limits returned by the API, plus the tenant's autonomy
    level and which levels it may move to."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    max_concession_pct: Decimal
    min_supplier_score: int
    spend_high_threshold: Decimal
    payment_terms_max_days: int
    allow_volume_commitments: bool
    allow_contract_changes: bool
    auto_send_low_risk: bool
    medium_requires_approval: bool
    created_at: datetime
    updated_at: datetime
    autonomy_level: int = 1
    autonomy_options: list[AutonomyOptionRead] = []
    # The tenant's base currency; spend_high_threshold is stored in it.
    base_currency: str = "USD"


class NegotiationPolicyUpdate(BaseModel):
    """Optional admin patch for negotiation policy limits."""

    model_config = ConfigDict(extra="forbid")

    max_concession_pct: Numeric5_2 | None = Field(default=None, ge=0, le=30)
    min_supplier_score: int | None = Field(default=None, ge=0, le=100)
    spend_high_threshold: Numeric18_6 | None = Field(default=None, gt=0)
    payment_terms_max_days: int | None = Field(default=None, ge=0, le=180)
    allow_volume_commitments: bool | None = None
    allow_contract_changes: bool | None = None
    auto_send_low_risk: bool | None = None
    medium_requires_approval: bool | None = None

    @field_validator("allow_contract_changes")
    @classmethod
    def reject_contract_changes(cls, value: bool | None) -> bool | None:
        """Contract changes are a critical action not available in the MVP."""

        if value:
            raise ValueError("contract changes are not available in MVP")
        return value


__all__ = ["AutonomyOptionRead", "NegotiationPolicyRead", "NegotiationPolicyUpdate"]
