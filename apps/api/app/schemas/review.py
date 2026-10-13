"""Typed review-queue request and response schemas."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.review import ReviewAudience, ReviewKind, ReviewStatus
from app.schemas.base import Numeric7_4, Numeric18_6
from app.schemas.subject_link import SubjectLink


class ConfirmPackAction(BaseModel):
    """Confirm the units represented by an unresolved item pack."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["confirm_pack"]
    units_per_pack: Numeric18_6 | None = Field(default=None, gt=0)


class ConfirmTaxAction(BaseModel):
    """Confirm one or both tax treatment fields on a quote line."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["confirm_tax"]
    tax_included: bool | None = None
    tax_rate: Numeric7_4 | None = Field(default=None, ge=0, le=1)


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


DismissReason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DiscardAction(BaseModel):
    """Dismiss a review item without applying a domain change, stating why."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["discard"]
    reason: DismissReason


class DismissRequest(BaseModel):
    """Body of the dismiss shortcut: the same required reason as the discard action."""

    model_config = ConfigDict(extra="forbid")

    reason: DismissReason


class ClassifyReplyManualAction(BaseModel):
    """Apply a human's classification of a supplier reply the model could not."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["classify_reply_manual"]
    kind: Literal["accept", "counter", "reject", "other"]
    counter_price: Numeric18_6 | None = Field(default=None, gt=0)
    currency: str | None = None
    terms_days: int | None = Field(default=None, ge=0)
    incoterm: str | None = None


class AcknowledgeAction(BaseModel):
    """Acknowledge a contract renewal or expiry alert without a domain change."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["acknowledge"]


class NoticeSentAction(BaseModel):
    """Record that a renewal notice was sent, without a domain change."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["notice_sent"]
    sent_on: date | None = None


class RemoveClaimAction(BaseModel):
    """Remove one firewall-blocked claim's sentence span from a drafted message.

    ``claim_text`` names the checked claim to remove -- the claim's own
    ``text`` for a claim tied to (bad) evidence, or the orphan token text for
    an unclaimed number, since an orphan has no claim id of its own.
    """

    model_config = ConfigDict(extra="forbid")

    action: Literal["remove_claim"]
    claim_text: str


class NewCanonicalItem(BaseModel):
    """Canonical item fields supplied by an explicit human review action."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    base_unit: str = Field(min_length=1)
    category: str | None = None
    pack_name: str | None = Field(default=None, min_length=1)
    units_per_pack: Numeric18_6 | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def units_need_a_pack(self) -> "NewCanonicalItem":
        if self.units_per_pack is not None and self.pack_name is None:
            raise ValueError("units_per_pack requires pack_name")
        return self


class NewPack(BaseModel):
    """A pack a person types for an existing canonical item; the units confirm it."""

    model_config = ConfigDict(extra="forbid")

    pack_name: str = Field(min_length=1)
    units_per_pack: Numeric18_6 = Field(gt=0)


class LinkItemAction(BaseModel):
    """Link a catalog row to a chosen item or explicitly create one first.

    A chosen item takes the supplier's pack too, as the mapping endpoint does
    (#759, #792): one of its packs (``item_pack_id``) or a new one (``new_pack``).
    """

    model_config = ConfigDict(extra="forbid")

    action: Literal["link_item"]
    canonical_item_id: UUID | None = None
    item_pack_id: UUID | None = None
    new_pack: NewPack | None = None
    create_item: NewCanonicalItem | None = None

    @model_validator(mode="after")
    def exactly_one_target(self) -> "LinkItemAction":
        if (self.canonical_item_id is None) == (self.create_item is None):
            raise ValueError("choose canonical_item_id or create_item, but not both")
        if self.item_pack_id is not None and self.new_pack is not None:
            raise ValueError("choose item_pack_id or new_pack, but not both")
        if self.create_item is not None and (
            self.item_pack_id is not None or self.new_pack is not None
        ):
            raise ValueError("a created item takes its pack from create_item")
        return self


ResolveAction = Annotated[
    ConfirmPackAction
    | ConfirmTaxAction
    | AttributeSupplierAction
    | MarkSenderTrustedAction
    | ClassifyReplyManualAction
    | RemoveClaimAction
    | LinkItemAction
    | AcknowledgeAction
    | NoticeSentAction
    | DiscardAction,
    Field(discriminator="action"),
]


class ReviewNames(BaseModel):
    """What a question is worded with, read from its subject's stored rows (#783).

    A field is null when the subject has no such fact. Numbers are stored values;
    the web only words them.
    """

    # Every field is in every response; the defaults only spare the read model from listing them.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    # The supplier the question is about (``review_supplier_id``): for a sender mismatch,
    # the one the email claims to be; for a pack, the one whose quote names it.
    supplier_name: str | None = None
    item_name: str | None = None
    base_unit: str | None = None
    # Sender mismatch: the address the email came from.
    sender_address: str | None = None
    # Pack questions: the pack asked about and its units, in base units, while unconfirmed.
    pack_name: str | None = None
    proposed_units: Decimal | None = None
    # Pack questions: the supplier's own text that names the pack, and the quote it is from.
    quote_text: str | None = None
    quote_reference: str | None = None


class ReviewItemOut(BaseModel):
    """A review item with SQL-computed age, a related subject summary and its names."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    kind: ReviewKind
    subject_type: str
    subject_id: UUID
    reason: str
    status: ReviewStatus
    resolution: dict[str, object] | None
    payload: dict[str, object] | None
    resolved_by: UUID | None
    resolved_at: datetime | None
    dedupe_key: str
    audience: ReviewAudience
    created_at: datetime
    updated_at: datetime
    age_days: int
    subject_summary: str | None
    subject_link: SubjectLink | None
    names: ReviewNames


__all__ = [
    "AcknowledgeAction",
    "AttributeSupplierAction",
    "ClassifyReplyManualAction",
    "ConfirmPackAction",
    "ConfirmTaxAction",
    "DiscardAction",
    "DismissRequest",
    "LinkItemAction",
    "MarkSenderTrustedAction",
    "NewCanonicalItem",
    "NewPack",
    "NoticeSentAction",
    "RemoveClaimAction",
    "ResolveAction",
    "ReviewItemOut",
    "ReviewNames",
]
