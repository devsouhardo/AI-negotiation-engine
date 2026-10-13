"""Typed savings-event API schemas.

No savings router exists yet, but the shape a future PATCH endpoint would
accept is fixed here so it is provably illegal to write: ``extra="forbid"``
plus the field allowlist below means a payload naming ``realized_price``,
``realized_savings``, ``realized_at``, or ``status`` is a Pydantic
``ValidationError`` before any handler runs -- the request body a real
endpoint would reject with a 422 (CLAUDE.md golden rule 2, issue #264 Don't).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.evidence import EvidenceRole, EvidenceSourceType
from app.models.opportunity import OpportunityConfidence
from app.models.savings import SavingsStage
from app.schemas.base import DisplayPrice, Numeric18_6


class SavingsPeriod(BaseModel):
    """Inclusive date bounds applied independently to each reached stage."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)

    from_: date | None = Field(default=None, alias="from")
    to: date | None = None

    @model_validator(mode="after")
    def validate_order(self) -> Self:
        """Reject a period whose lower bound comes after its upper bound."""

        if self.from_ is not None and self.to is not None and self.from_ > self.to:
            raise ValueError("from must not be after to")
        return self


class SavingsStageCounts(BaseModel):
    """How many savings events each stage figure sums, under the same filters."""

    model_config = ConfigDict(extra="forbid")

    identified: int
    asked: int
    agreed: int
    realized: int


class SavingsSummary(BaseModel):
    """Independent funnel amounts, never a cross-stage aggregate."""

    model_config = ConfigDict(extra="forbid")

    # None when the stage has an amount no FX rate converts into ``currency``;
    # ``unavailable`` then names the stage and why (golden rule 6, #646).
    identified: Decimal | None
    identified_probable: Decimal | None
    asked: Decimal | None
    agreed: Decimal | None
    realized: Decimal | None
    unavailable: dict[str, str] = Field(default_factory=dict)
    currency: str
    period: SavingsPeriod
    counts: SavingsStageCounts
    # Events with no stage reached in the period, so an empty period can say how many
    # fall elsewhere; 0 without a period.
    other_periods: int

    @model_validator(mode="before")
    @classmethod
    def reject_cross_stage_field(cls, value: object) -> object:
        """Keep a future schema edit from adding a misleading aggregate field."""

        if "total" in cls.model_fields:
            raise ValueError("SavingsSummary must not define a total field")
        if "net" in cls.model_fields:
            raise ValueError("SavingsSummary must not define a net field")
        return value


class SavingsByRow(BaseModel):
    """One SQL-grouped row for a supplier, item, or calendar month."""

    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    month: str | None = None
    supplier_id: UUID | None = None
    item_id: UUID | None = None
    # None when an amount in this group has no FX rate into the base currency.
    identified: Decimal | None
    identified_probable: Decimal | None
    asked: Decimal | None
    agreed: Decimal | None
    realized: Decimal | None


class SavingsByResponse(BaseModel):
    """Breakdown rows returned by one of the supported dimensions."""

    model_config = ConfigDict(extra="forbid")

    dimension: str
    currency: str
    period: SavingsPeriod
    rows: list[SavingsByRow]


class SavingsEvidenceRef(BaseModel):
    """One evidence row behind a savings event, named and dated for the screen (#610)."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: UUID
    role: EvidenceRole
    source_type: EvidenceSourceType
    reference: str
    date: date
    supplier_name: str
    href: str | None


class SavingsEventRead(BaseModel):
    """Flat event columns shared by JSON and CSV exports."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    supplier_id: UUID
    supplier_name: str
    item_id: UUID
    item_name: str
    negotiation_id: UUID | None
    status: SavingsStage
    confidence: OpportunityConfidence
    baseline_date: date
    baseline_source: str
    baseline_price: DisplayPrice
    # The lower unit price the saving was found at (a cheaper quote or another
    # supplier's invoice), from its opportunity's evidence; null for kinds whose
    # evidence is the raised price, or when no opportunity is linked (#797).
    found_price: DisplayPrice | None
    target_price: Decimal | None
    agreed_price: Decimal | None
    realized_price: Decimal | None
    quantity: Decimal
    currency: str
    identified_savings: Decimal | None
    agreed_savings: Decimal | None
    realized_savings: Decimal | None
    identified_at: datetime | None
    asked_at: datetime | None
    agreed_at: datetime | None
    realized_at: datetime | None
    evidence_ids: list[UUID]
    invoice_ids: list[UUID]
    approval_id: UUID | None
    # Who decided the approval behind the agreed price: their name (else email), or
    # "Policy" when policy approved it on its own.
    approved_by: str | None
    evidence: list[SavingsEvidenceRef]


class SavingsEventPatch(BaseModel):
    """The only fields a human may ever adjust on a savings event by hand."""

    model_config = ConfigDict(extra="forbid")

    target_price: Numeric18_6 | None = None


__all__ = [
    "SavingsByResponse",
    "SavingsByRow",
    "SavingsEventPatch",
    "SavingsEventRead",
    "SavingsEvidenceRef",
    "SavingsPeriod",
    "SavingsStageCounts",
    "SavingsSummary",
]
