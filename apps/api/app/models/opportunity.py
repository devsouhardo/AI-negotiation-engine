"""A detected saving opportunity, its evidence chain, and its lifecycle."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Self
from uuid import UUID

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class OpportunityKind(StrEnum):
    """The deterministic detector that produced an opportunity."""

    CHEAPER_QUOTE = "cheaper_quote"
    CONTRACT_BREACH = "contract_breach"
    ANOMALY = "anomaly"
    CONSOLIDATION = "consolidation"
    TERMS = "terms"


class OpportunityConfidence(StrEnum):
    """The same three-level confidence used across comparisons (#230)."""

    VERIFIED = "verified"
    PROBABLE = "probable"
    UNVERIFIED = "unverified"


class OpportunityStatus(StrEnum):
    """Lifecycle states. Opportunities are never deleted, only re-statused."""

    OPEN = "open"
    DISMISSED = "dismissed"
    NEGOTIATING = "negotiating"
    WON = "won"
    LOST = "lost"


class Opportunity(TenantMixin, TimestampMixin, Base):
    """A kind, a confidence, an evidence chain and, when earned, a savings number."""

    __tablename__ = "opportunity"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("canonical_item.id"), nullable=True
    )
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("supplier.id"), nullable=False)
    baseline_observation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("price_observation.id"), nullable=True
    )
    alternative_type: Mapped[str] = mapped_column(Text, nullable=False)
    alternative_id: Mapped[UUID] = mapped_column(nullable=False)
    confidence: Mapped[str] = mapped_column(Text, nullable=False)
    identified_savings: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    annual_volume: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default=OpportunityStatus.OPEN.value, server_default="open"
    )
    dedupe_key: Mapped[str] = mapped_column(Text, nullable=False)
    detector_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    last_scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    dismiss_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Set when a rescan no longer finds the saving a negotiating opportunity
    # was opened on (#623); submit and send refuse until the buyer acknowledges.
    baseline_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "kind IN ('cheaper_quote', 'contract_breach', 'anomaly', 'consolidation', 'terms')",
            name="valid_kind",
        ),
        CheckConstraint(
            "confidence IN ('verified', 'probable', 'unverified')",
            name="valid_confidence",
        ),
        CheckConstraint(
            "status IN ('open', 'dismissed', 'negotiating', 'won', 'lost')",
            name="valid_status",
        ),
        CheckConstraint(
            "confidence <> 'unverified' OR identified_savings IS NULL",
            name="no_savings_unverified",
        ),
        CheckConstraint(
            "identified_savings IS NULL OR identified_savings >= 0",
            name="savings_nonnegative",
        ),
        Index("ix_opportunity_tenant_status_kind", "tenant_id", "status", "kind"),
        Index("ix_opportunity_tenant_canonical_item", "tenant_id", "canonical_item_id"),
        UniqueConstraint("tenant_id", "dedupe_key", name="uq_opportunity_tenant_dedupe_key"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors all persisted opportunity fields
        cls,
        *,
        tenant_id: UUID,
        kind: OpportunityKind | str,
        supplier_id: UUID,
        alternative_type: str,
        alternative_id: UUID,
        confidence: OpportunityConfidence | str,
        currency: str,
        annual_volume: Decimal,
        dedupe_key: str,
        last_scanned_at: datetime,
        canonical_item_id: UUID | None = None,
        baseline_observation_id: UUID | None = None,
        identified_savings: Decimal | None = None,
        status: OpportunityStatus | str = OpportunityStatus.OPEN,
        detector_version: int = 1,
        dismiss_reason: str | None = None,
    ) -> Self:
        """Build an opportunity with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            kind=kind.value if isinstance(kind, OpportunityKind) else kind,
            canonical_item_id=canonical_item_id,
            supplier_id=supplier_id,
            baseline_observation_id=baseline_observation_id,
            alternative_type=alternative_type,
            alternative_id=alternative_id,
            confidence=(
                confidence.value if isinstance(confidence, OpportunityConfidence) else confidence
            ),
            identified_savings=identified_savings,
            currency=currency,
            annual_volume=annual_volume,
            status=status.value if isinstance(status, OpportunityStatus) else status,
            dedupe_key=dedupe_key,
            detector_version=detector_version,
            last_scanned_at=last_scanned_at,
            dismiss_reason=dismiss_reason,
        )


__all__ = ["Opportunity", "OpportunityConfidence", "OpportunityKind", "OpportunityStatus"]
