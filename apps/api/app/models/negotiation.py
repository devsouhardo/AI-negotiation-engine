"""Negotiation records and supplier-facing messages."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Self
from uuid import UUID

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7

if TYPE_CHECKING:
    from app.models.document import Document


class NegotiationState(StrEnum):
    """The persisted states of a supplier negotiation."""

    INITIATED = "INITIATED"
    TARGET_SET = "TARGET_SET"
    ASK_DRAFTED = "ASK_DRAFTED"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    SENT = "SENT"
    SUPPLIER_RESPONSE = "SUPPLIER_RESPONSE"
    ACCEPT = "ACCEPT"
    COUNTER = "COUNTER"
    REJECT = "REJECT"
    CLOSED = "CLOSED"


class RiskTier(StrEnum):
    """Policy risk tiers used by negotiations and approvals."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Negotiation(TenantMixin, TimestampMixin, Base):
    """A negotiation over one canonical item with one supplier."""

    __tablename__ = "negotiation"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("supplier.id"), nullable=False)
    canonical_item_id: Mapped[UUID] = mapped_column(ForeignKey("canonical_item.id"), nullable=False)
    opportunity_id: Mapped[UUID | None] = mapped_column(ForeignKey("opportunity.id"), nullable=True)
    state: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=NegotiationState.INITIATED.value,
        server_default=NegotiationState.INITIATED.value,
    )
    round: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    target_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    walk_away_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    reference_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    baseline_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    risk_tier: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), nullable=False)
    closed_outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The next ask is being drafted by the draft_ask job since this instant (#754);
    # a failed draft leaves its reason in draft_error for the buyer.
    draft_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    draft_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The day an approved counter's price takes effect (#785); set when its accept is approved.
    agreed_from: Mapped[date | None] = mapped_column(Date, nullable=True)

    messages: Mapped[list["NegotiationMessage"]] = relationship(
        back_populates="negotiation",
        cascade="all, delete-orphan",
        lazy="selectin",
        # created_at is the transaction's now(); two messages written in one
        # transaction tie on it, and the time-ordered uuid7 id breaks the tie.
        order_by="[NegotiationMessage.created_at, NegotiationMessage.id]",
    )

    __table_args__ = (
        CheckConstraint(
            "state IN ('INITIATED', 'TARGET_SET', 'ASK_DRAFTED', 'WAITING_APPROVAL', "
            "'SENT', 'SUPPLIER_RESPONSE', 'ACCEPT', 'COUNTER', 'REJECT', 'CLOSED')",
            name="valid_state",
        ),
        CheckConstraint(
            "risk_tier IS NULL OR risk_tier IN ('low', 'medium', 'high', 'critical')",
            name="valid_risk_tier",
        ),
        CheckConstraint(
            "closed_outcome IS NULL OR closed_outcome IN ('won', 'lost')",
            name="valid_closed_outcome",
        ),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors persisted negotiation fields
        cls,
        *,
        tenant_id: UUID,
        supplier_id: UUID,
        canonical_item_id: UUID,
        owner_user_id: UUID,
        currency: str,
        opportunity_id: UUID | None = None,
        state: NegotiationState = NegotiationState.INITIATED,
        round: int = 1,
        target_price: Decimal | None = None,
        walk_away_price: Decimal | None = None,
        reference_price: Decimal | None = None,
        baseline_price: Decimal | None = None,
        risk_tier: RiskTier | None = None,
        closed_outcome: str | None = None,
        closed_at: datetime | None = None,
    ) -> Self:
        """Build a negotiation with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            supplier_id=supplier_id,
            canonical_item_id=canonical_item_id,
            opportunity_id=opportunity_id,
            state=state.value,
            round=round,
            target_price=target_price,
            walk_away_price=walk_away_price,
            reference_price=reference_price,
            baseline_price=baseline_price,
            currency=currency,
            risk_tier=risk_tier.value if risk_tier is not None else None,
            owner_user_id=owner_user_id,
            closed_outcome=closed_outcome,
            closed_at=closed_at,
        )


class NegotiationMessage(TenantMixin, TimestampMixin, Base):
    """One draft, sent message, or inbound supplier response."""

    __tablename__ = "negotiation_message"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    negotiation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("negotiation.id", ondelete="CASCADE"), nullable=True
    )
    rfq_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("rfq.id", ondelete="CASCADE"), nullable=True, index=True
    )
    supplier_id: Mapped[UUID | None] = mapped_column(ForeignKey("supplier.id"), nullable=True)
    round: Mapped[int] = mapped_column(Integer, nullable=False)
    direction: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    claims: Mapped[list[object]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="'[]'::jsonb"
    )
    firewall_result: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    message_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    in_reply_to: Mapped[str | None] = mapped_column(Text, nullable=True)
    document_id: Mapped[UUID | None] = mapped_column(ForeignKey("document.id"), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    classification: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)

    negotiation: Mapped[Negotiation | None] = relationship(back_populates="messages")
    document: Mapped["Document | None"] = relationship()

    __table_args__ = (
        CheckConstraint("direction IN ('out', 'in')", name="valid_direction"),
        CheckConstraint(
            "status IN ('draft', 'blocked', 'approved', 'awaiting_manual_send', "
            "'sent', 'received')",
            name="valid_status",
        ),
        Index(
            "ix_negotiation_message_negotiation_round_direction",
            "negotiation_id",
            "round",
            "direction",
        ),
        UniqueConstraint("rfq_id", "supplier_id", name="uq_negotiation_message_rfq_supplier"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors persisted message fields
        cls,
        *,
        tenant_id: UUID,
        negotiation_id: UUID | None = None,
        rfq_id: UUID | None = None,
        supplier_id: UUID | None = None,
        round: int,
        direction: str,
        status: str,
        body: str,
        claims: list[object] | None = None,
        firewall_result: dict[str, object] | None = None,
        message_id: str | None = None,
        in_reply_to: str | None = None,
        document_id: UUID | None = None,
        sent_at: datetime | None = None,
        classification: dict[str, object] | None = None,
    ) -> Self:
        """Build a negotiation message with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            negotiation_id=negotiation_id,
            rfq_id=rfq_id,
            supplier_id=supplier_id,
            round=round,
            direction=direction,
            status=status,
            body=body,
            claims=[] if claims is None else claims,
            firewall_result=firewall_result,
            message_id=message_id,
            in_reply_to=in_reply_to,
            document_id=document_id,
            sent_at=sent_at,
            classification=classification,
        )


__all__ = ["Negotiation", "NegotiationMessage", "NegotiationState", "RiskTier"]
