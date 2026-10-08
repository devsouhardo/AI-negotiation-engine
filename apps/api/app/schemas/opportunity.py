"""Typed opportunity API schemas.

``identified_savings`` is forced to ``None`` whenever ``confidence`` is
``unverified``, regardless of what a stored row carries: belt and braces
alongside the database check (CLAUDE.md golden rule 6 -- a false saving is
worse than a missed one).
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.opportunity import OpportunityConfidence, OpportunityKind, OpportunityStatus
from app.schemas.evidence import EvidenceItemOut


class OpportunitySupplierOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class OpportunityItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class OpportunityOut(BaseModel):
    """One opportunity row, as it appears in the list."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: OpportunityKind
    status: OpportunityStatus
    confidence: OpportunityConfidence
    title: str
    supplier: OpportunitySupplierOut
    item: OpportunityItemOut | None
    identified_savings: Decimal | None
    currency: str
    annual_volume: Decimal
    can_negotiate: bool
    negotiate_block_reason: str | None
    dismiss_reason: str | None
    baseline_changed_at: datetime | None = None
    last_scanned_at: datetime
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def _no_savings_when_unverified(self) -> "OpportunityOut":
        is_unverified = self.confidence == OpportunityConfidence.UNVERIFIED
        if is_unverified and self.identified_savings is not None:
            object.__setattr__(self, "identified_savings", None)
        return self


class OpportunityDetailOut(OpportunityOut):
    """The list row plus the full ordered evidence chain (#235)."""

    baseline_observation_id: UUID | None
    alternative_type: str
    alternative_id: UUID
    evidence_chain: list[EvidenceItemOut]


class OpportunityPage(BaseModel):
    items: list[OpportunityOut]
    total: int
    limit: int
    offset: int


class OpportunityDismiss(BaseModel):
    # Stripped before min_length, so a blank reason cannot overwrite a real one (#631).
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=1)


__all__ = [
    "OpportunityDetailOut",
    "OpportunityDismiss",
    "OpportunityItemOut",
    "OpportunityOut",
    "OpportunityPage",
    "OpportunitySupplierOut",
]
