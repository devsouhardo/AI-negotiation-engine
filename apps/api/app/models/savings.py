"""Four-stage savings events recorded in the procurement ledger."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Self
from uuid import UUID

from sqlalchemy import CHAR, CheckConstraint, Date, DateTime, ForeignKey, Numeric, Text, Uuid, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7
from app.models.opportunity import OpportunityConfidence

if TYPE_CHECKING:
    from app.models.approval import Approval
    from app.models.item import CanonicalItem
    from app.models.negotiation import Negotiation
    from app.models.price_observation import PriceObservation
    from app.models.supplier import Supplier


class SavingsStage(StrEnum):
    """The independent lifecycle stages for one savings event."""

    IDENTIFIED = "identified"
    ASKED = "asked"
    AGREED = "agreed"
    REALIZED = "realized"
    CANCELLED = "cancelled"


class SavingsEvent(TenantMixin, TimestampMixin, Base):
    """A potential, negotiated, or realized saving with its evidence links."""

    __tablename__ = "savings_event"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    canonical_item_id: Mapped[UUID] = mapped_column(ForeignKey("canonical_item.id"), nullable=False)
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("supplier.id"), nullable=False)
    negotiation_id: Mapped[UUID | None] = mapped_column(ForeignKey("negotiation.id"), nullable=True)
    opportunity_id: Mapped[UUID | None] = mapped_column(ForeignKey("opportunity.id"), nullable=True)
    baseline_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    baseline_source: Mapped[str] = mapped_column(Text, nullable=False)
    baseline_observation_id: Mapped[UUID] = mapped_column(
        ForeignKey("price_observation.id"), nullable=False
    )
    baseline_date: Mapped[date] = mapped_column(Date, nullable=False)
    target_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    agreed_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    realized_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    identified_savings: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    agreed_savings: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    realized_savings: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    identified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    agreed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    realized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    evidence_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid()), nullable=False, default=list, server_default=text("'{}'::uuid[]")
    )
    invoice_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid()), nullable=False, default=list, server_default=text("'{}'::uuid[]")
    )
    approval_id: Mapped[UUID | None] = mapped_column(ForeignKey("approval.id"), nullable=True)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=SavingsStage.IDENTIFIED.value,
        server_default=SavingsStage.IDENTIFIED.value,
    )
    confidence: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=OpportunityConfidence.VERIFIED.value,
        server_default=OpportunityConfidence.VERIFIED.value,
    )

    canonical_item: Mapped["CanonicalItem"] = relationship()
    supplier: Mapped["Supplier"] = relationship()
    negotiation: Mapped["Negotiation | None"] = relationship()
    baseline_observation: Mapped["PriceObservation"] = relationship()
    approval: Mapped["Approval | None"] = relationship()

    __table_args__ = (
        CheckConstraint(
            "status IN ('identified', 'asked', 'agreed', 'realized', 'cancelled')",
            name="valid_status",
        ),
        CheckConstraint(
            "confidence IN ('verified', 'probable')",
            name="valid_confidence",
        ),
        CheckConstraint(
            "realized_price IS NULL OR agreed_price IS NOT NULL",
            name="realized_requires_agreed",
        ),
        CheckConstraint(
            "identified_savings IS NULL OR identified_savings >= 0",
            name="identified_savings_nonnegative",
        ),
        CheckConstraint(
            "agreed_savings IS NULL OR agreed_savings >= 0",
            name="agreed_savings_nonnegative",
        ),
        CheckConstraint(
            "realized_savings IS NULL OR realized_savings >= 0",
            name="realized_savings_nonnegative",
        ),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors persisted savings fields
        cls,
        *,
        tenant_id: UUID,
        canonical_item_id: UUID,
        supplier_id: UUID,
        baseline_price: Decimal,
        baseline_source: str,
        baseline_observation_id: UUID,
        baseline_date: date,
        quantity: Decimal,
        currency: str,
        negotiation_id: UUID | None = None,
        opportunity_id: UUID | None = None,
        target_price: Decimal | None = None,
        agreed_price: Decimal | None = None,
        realized_price: Decimal | None = None,
        identified_savings: Decimal | None = None,
        agreed_savings: Decimal | None = None,
        realized_savings: Decimal | None = None,
        identified_at: datetime | None = None,
        asked_at: datetime | None = None,
        agreed_at: datetime | None = None,
        realized_at: datetime | None = None,
        evidence_ids: list[UUID] | None = None,
        invoice_ids: list[UUID] | None = None,
        approval_id: UUID | None = None,
        status: SavingsStage = SavingsStage.IDENTIFIED,
        confidence: OpportunityConfidence | str = OpportunityConfidence.VERIFIED,
    ) -> Self:
        """Build a savings event with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            canonical_item_id=canonical_item_id,
            supplier_id=supplier_id,
            negotiation_id=negotiation_id,
            opportunity_id=opportunity_id,
            baseline_price=baseline_price,
            baseline_source=baseline_source,
            baseline_observation_id=baseline_observation_id,
            baseline_date=baseline_date,
            target_price=target_price,
            agreed_price=agreed_price,
            realized_price=realized_price,
            quantity=quantity,
            currency=currency,
            identified_savings=identified_savings,
            agreed_savings=agreed_savings,
            realized_savings=realized_savings,
            identified_at=identified_at,
            asked_at=asked_at,
            agreed_at=agreed_at,
            realized_at=realized_at,
            evidence_ids=[] if evidence_ids is None else evidence_ids,
            invoice_ids=[] if invoice_ids is None else invoice_ids,
            approval_id=approval_id,
            status=status.value,
            confidence=(
                confidence.value if isinstance(confidence, OpportunityConfidence) else confidence
            ),
        )


__all__ = ["SavingsEvent", "SavingsStage"]
