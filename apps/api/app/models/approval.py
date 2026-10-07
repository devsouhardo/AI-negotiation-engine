"""Human approval records for high-impact procurement actions."""

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Self
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7
from app.models.negotiation import RiskTier

if TYPE_CHECKING:
    from app.models.tenant import AppUser


class ApprovalStatus(StrEnum):
    """The persisted states of an approval request."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    AUTO = "auto"
    # The negotiation closed before anyone decided (#647).
    CANCELLED = "cancelled"


class Approval(TenantMixin, TimestampMixin, Base):
    """A policy decision requiring, or recording, human approval."""

    __tablename__ = "approval"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    subject_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_id: Mapped[UUID] = mapped_column(nullable=False)
    risk_tier: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=ApprovalStatus.PENDING.value,
        server_default=ApprovalStatus.PENDING.value,
    )
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), nullable=False)
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    policy_result: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    risk_assessment: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # The terms as requested (#633): the negotiation's live target moves on a counter accept.
    subject_snapshot: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )

    requester: Mapped["AppUser"] = relationship(foreign_keys=[requested_by])
    decider: Mapped["AppUser | None"] = relationship(foreign_keys=[decided_by])

    __table_args__ = (
        CheckConstraint(
            "subject_type IN ('negotiation_message', 'negotiation', 'purchase_order')",
            name="valid_subject_type",
        ),
        CheckConstraint(
            "risk_tier IN ('low', 'medium', 'high', 'critical')",
            name="valid_risk_tier",
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'auto', 'cancelled')",
            name="valid_status",
        ),
        Index("ix_approval_tenant_status", "tenant_id", "status"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors persisted approval fields
        cls,
        *,
        tenant_id: UUID,
        subject_type: str,
        subject_id: UUID,
        risk_tier: RiskTier,
        requested_by: UUID,
        reason: str,
        policy_result: dict[str, object] | None = None,
        risk_assessment: dict[str, object] | None = None,
        subject_snapshot: dict[str, object] | None = None,
        status: ApprovalStatus = ApprovalStatus.PENDING,
        decided_by: UUID | None = None,
        decided_at: datetime | None = None,
    ) -> Self:
        """Build an approval with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            subject_type=subject_type,
            subject_id=subject_id,
            risk_tier=risk_tier.value,
            status=status.value,
            requested_by=requested_by,
            decided_by=decided_by,
            decided_at=decided_at,
            reason=reason,
            policy_result={} if policy_result is None else policy_result,
            risk_assessment={} if risk_assessment is None else risk_assessment,
            subject_snapshot={} if subject_snapshot is None else subject_snapshot,
        )


__all__ = ["Approval", "ApprovalStatus"]
