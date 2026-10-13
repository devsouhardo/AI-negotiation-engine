"""Typed contract and contract-constraint API schemas."""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.contract import ConstraintKind
from app.rules.contract_dates import ExpiryStatus
from app.schemas.base import Int32, Numeric4_3


class _Value(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PricingValue(_Value):
    basis: Literal["fixed_list", "quote_based", "rate_card"]


class MinVolumeValue(_Value):
    amount: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    period: Literal["year", "month"]

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.upper()
            if not re.fullmatch(r"[A-Z]{3}", normalized):
                raise ValueError("currency must contain exactly three letters")
            return normalized
        return value


class PaymentTermsValue(_Value):
    net_days: int = Field(ge=0)
    discount_pct: Decimal | None = Field(default=None, ge=0, le=1)
    discount_days: int | None = Field(default=None, ge=0)


class RenewalValue(_Value):
    auto: bool
    term_months: int | None = Field(default=None, ge=1)
    notice_days: int | None = Field(default=None, ge=0)


class TerminationValue(_Value):
    notice_days: int = Field(ge=0)
    for_convenience: bool


class ExclusivityValue(_Value):
    exclusive: bool


class PriceAdjustmentValue(_Value):
    index: str | None = None
    cap_pct: Decimal | None = Field(default=None, ge=0, le=1)


class ConfidentialityValue(_Value):
    pricing_confidential: bool


class DatesValue(_Value):
    effective_at: date | None = None
    expires_at: date | None = None


class _ConstraintBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause_text: str = Field(min_length=1)
    clause_ref: str | None = None
    page: Int32 | None = Field(default=None, gt=0)
    extraction_confidence: Numeric4_3 | None = Field(default=None, ge=0, le=1)


class PricingConstraint(_ConstraintBase):
    kind: Literal[ConstraintKind.PRICING]
    value: PricingValue


class DatesConstraint(_ConstraintBase):
    kind: Literal[ConstraintKind.DATES]
    value: DatesValue


class MinVolumeConstraint(_ConstraintBase):
    kind: Literal[ConstraintKind.MIN_VOLUME]
    value: MinVolumeValue


class PaymentTermsConstraint(_ConstraintBase):
    kind: Literal[ConstraintKind.PAYMENT_TERMS]
    value: PaymentTermsValue


class RenewalConstraint(_ConstraintBase):
    kind: Literal[ConstraintKind.RENEWAL]
    value: RenewalValue


class TerminationConstraint(_ConstraintBase):
    kind: Literal[ConstraintKind.TERMINATION]
    value: TerminationValue


class ExclusivityConstraint(_ConstraintBase):
    kind: Literal[ConstraintKind.EXCLUSIVITY]
    value: ExclusivityValue


class PriceAdjustmentConstraint(_ConstraintBase):
    kind: Literal[ConstraintKind.PRICE_ADJUSTMENT]
    value: PriceAdjustmentValue


class ConfidentialityConstraint(_ConstraintBase):
    kind: Literal[ConstraintKind.CONFIDENTIALITY]
    value: ConfidentialityValue


ConstraintValue = Annotated[
    DatesConstraint
    | PricingConstraint
    | MinVolumeConstraint
    | PaymentTermsConstraint
    | RenewalConstraint
    | TerminationConstraint
    | ExclusivityConstraint
    | PriceAdjustmentConstraint
    | ConfidentialityConstraint,
    Field(discriminator="kind"),
]
ConstraintCreate = ConstraintValue


class ContractCreate(BaseModel):
    """Fields accepted when creating a contract."""

    model_config = ConfigDict(extra="forbid")

    supplier_id: UUID
    document_id: UUID | None = None
    reference: str | None = None
    effective_at: date
    expires_at: date | None = None
    constraints: list[ConstraintValue] = Field(default_factory=list)


class ContractConstraintUseOut(BaseModel):
    """An opportunity or deterministic rule that consumes a contract clause.

    An opportunity's label is its item's name (#798); a rule's is the rule's name.
    """

    type: Literal["opportunity", "rule"]
    id: UUID | None = None
    label: str


class ContractConstraintOut(BaseModel):
    """A persisted structured constraint."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    contract_id: UUID
    kind: ConstraintKind
    value: dict[str, object]
    clause_text: str
    clause_ref: str | None
    page: int | None
    extraction_confidence: Decimal | None
    needs_review: bool
    review_item_id: UUID | None = None
    used_by: list[ContractConstraintUseOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ContractOut(BaseModel):
    """A persisted contract with all of its constraints."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    supplier_id: UUID
    supplier_name: str | None
    document_id: UUID | None
    reference: str | None
    label: str
    effective_at: date
    expires_at: date | None
    constraints: list[ContractConstraintOut]
    created_at: datetime
    updated_at: datetime
    days_to_expiry: int | None
    renewal_notice_missed: bool
    # The last day to give notice against an accepted auto-renewal clause (#798).
    renewal_notice_due: date | None
    # Active and inside the expiry alert's window (app/rules/contract_dates.py).
    expiring_soon: bool
    expiry_status: ExpiryStatus
    renewed_until: date | None


class ContractPage(BaseModel):
    """A bounded contract listing."""

    items: list[ContractOut]
    total: int
    limit: int
    offset: int


__all__ = [
    "ConfidentialityConstraint",
    "ConfidentialityValue",
    "ConstraintCreate",
    "ConstraintValue",
    "ContractConstraintOut",
    "ContractConstraintUseOut",
    "ContractCreate",
    "ContractOut",
    "ContractPage",
    "DatesConstraint",
    "DatesValue",
    "ExclusivityConstraint",
    "ExclusivityValue",
    "MinVolumeConstraint",
    "MinVolumeValue",
    "PaymentTermsConstraint",
    "PaymentTermsValue",
    "PriceAdjustmentConstraint",
    "PriceAdjustmentValue",
    "PricingConstraint",
    "PricingValue",
    "RenewalConstraint",
    "RenewalValue",
    "TerminationConstraint",
    "TerminationValue",
]
