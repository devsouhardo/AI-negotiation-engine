"""Typed items waiting for a human to resolve an uncertain outcome."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin


class ReviewKind(StrEnum):
    """The finite set of deterministic reasons an item enters review."""

    LOW_CONFIDENCE_EXTRACTION = "low_confidence_extraction"
    ITEM_MATCH = "item_match"
    PACK_UNRESOLVED = "pack_unresolved"
    TAX_UNRESOLVED = "tax_unresolved"
    SENDER_MISMATCH = "sender_mismatch"
    FIREWALL_BLOCKED = "firewall_blocked"
    FABRICATED_NUMBER = "fabricated_number"
    RETENTION_BLOCKED = "retention_blocked"
    CONTRACT_RENEWAL = "contract_renewal"
    CONTRACT_EXPIRY = "contract_expiry"
    ASSUMPTION = "assumption"
    BASELINE_CHANGED = "baseline_changed"
    OTHER = "other"


class ReviewStatus(StrEnum):
    """Lifecycle states for a human review item."""

    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class ReviewAudience(StrEnum):
    """Who a review item is assigned to."""

    BUYER = "buyer"
    ADMIN = "admin"


class ReviewItem(TenantMixin, TimestampMixin, Base):
    """A typed uncertainty that must be resolved or dismissed by a human."""

    __tablename__ = "review_item"

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    subject_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_id: Mapped[UUID] = mapped_column(nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=ReviewStatus.OPEN,
        server_default=ReviewStatus.OPEN.value,
    )
    resolution: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    payload: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    resolved_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("app_user.id"),
        nullable=True,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dedupe_key: Mapped[str] = mapped_column(Text, nullable=False)
    audience: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=ReviewAudience.BUYER,
        server_default=ReviewAudience.BUYER.value,
    )

    __table_args__ = (
        CheckConstraint(
            f"kind IN ({', '.join(repr(kind.value) for kind in ReviewKind)})",
            name="valid_kind",
        ),
        CheckConstraint(
            f"status IN ({', '.join(repr(status.value) for status in ReviewStatus)})",
            name="valid_status",
        ),
        CheckConstraint(
            f"audience IN ({', '.join(repr(a.value) for a in ReviewAudience)})",
            name="valid_audience",
        ),
        UniqueConstraint(
            "tenant_id",
            "dedupe_key",
            name="uq_review_item_tenant_dedupe_key",
        ),
        Index("ix_review_item_tenant_status_kind", "tenant_id", "status", "kind"),
    )


__all__ = ["ReviewAudience", "ReviewItem", "ReviewKind", "ReviewStatus"]
