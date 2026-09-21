"""Typed review-queue request and response schemas."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.review import ReviewKind, ReviewStatus


class ConfirmPackAction(BaseModel):
    """Confirm the units represented by an unresolved item pack."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["confirm_pack"]
    units_per_pack: Decimal | None = Field(default=None, gt=0)


class ConfirmTaxAction(BaseModel):
    """Confirm one or both tax treatment fields on a quote line."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["confirm_tax"]
    tax_included: bool | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=1)


class AttributeSupplierAction(BaseModel):
    """Attribute a sender-mismatch document to a known supplier."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["attribute_supplier"]
    supplier_id: UUID


class MarkSenderTrustedAction(BaseModel):
    """Mark a sender as trusted for a known supplier, update contact, and re-enqueue parsing."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["mark_sender_trusted"]
    supplier_id: UUID


class DiscardAction(BaseModel):
    """Dismiss a review item without applying a domain change."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["discard"]


class ClassifyReplyManualAction(BaseModel):
    """Apply a human's classification of a supplier reply the model could not."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["classify_reply_manual"]
    kind: Literal["accept", "counter", "reject", "other"]
    counter_price: Decimal | None = Field(default=None, gt=0)
    currency: str | None = None
    terms_days: int | None = Field(default=None, ge=0)
    incoterm: str | None = None


class RemoveClaimAction(BaseModel):
    """Remove one firewall-blocked claim's sentence span from a drafted message.

    ``claim_text`` names the checked claim to remove -- the claim's own
    ``text`` for a claim tied to (bad) evidence, or the orphan token text for
    an unclaimed number, since an orphan has no claim id of its own.
    """

    model_config = ConfigDict(extra="forbid")

    action: Literal["remove_claim"]
    claim_text: str


ResolveAction = Annotated[
    ConfirmPackAction
    | ConfirmTaxAction
    | AttributeSupplierAction
    | MarkSenderTrustedAction
    | ClassifyReplyManualAction
    | RemoveClaimAction
    | DiscardAction,
    Field(discriminator="action"),
]


class ReviewItemOut(BaseModel):
    """A review item with SQL-computed age and a related subject summary."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    kind: ReviewKind
    subject_type: str
    subject_id: UUID
    reason: str
    status: ReviewStatus
    resolution: dict[str, object] | None
    resolved_by: UUID | None
    resolved_at: datetime | None
    dedupe_key: str
    created_at: datetime
    updated_at: datetime
    age_days: int
    subject_summary: str | None


__all__ = [
    "AttributeSupplierAction",
    "ClassifyReplyManualAction",
    "ConfirmPackAction",
    "ConfirmTaxAction",
    "DiscardAction",
    "MarkSenderTrustedAction",
    "RemoveClaimAction",
    "ResolveAction",
    "ReviewItemOut",
]
