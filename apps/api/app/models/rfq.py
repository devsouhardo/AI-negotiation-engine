"""RFQs and their requested lines."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Self
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class RfqStatus(StrEnum):
    """The lifecycle state of an RFQ."""

    DRAFT = "draft"
    SENT = "sent"
    CLOSED = "closed"


class Rfq(TenantMixin, TimestampMixin, Base):
    """A request for quote sent, or to be sent, to one or more suppliers."""

    __tablename__ = "rfq"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    purchase_request_id: Mapped[UUID | None] = mapped_column(nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default=RfqStatus.DRAFT.value, server_default="draft"
    )
    due_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    lines: Mapped[list["RfqLine"]] = relationship(
        back_populates="rfq",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="RfqLine.line_no",
    )

    __table_args__ = (
        CheckConstraint("status IN ('draft', 'sent', 'closed')", name="valid_status"),
        Index("ix_rfq_tenant_status", "tenant_id", "status"),
    )

    @classmethod
    def new(
        cls,
        *,
        tenant_id: UUID,
        title: str,
        purchase_request_id: UUID | None = None,
        status: RfqStatus = RfqStatus.DRAFT,
        due_at: date | None = None,
    ) -> Self:
        """Build an RFQ with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            purchase_request_id=purchase_request_id,
            title=title,
            status=status.value,
            due_at=due_at,
        )


class RfqLine(TenantMixin, TimestampMixin, Base):
    """One canonical item and quantity requested on an RFQ."""

    __tablename__ = "rfq_line"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    rfq_id: Mapped[UUID] = mapped_column(ForeignKey("rfq.id", ondelete="CASCADE"), nullable=False)
    line_no: Mapped[int] = mapped_column(nullable=False)
    canonical_item_id: Mapped[UUID] = mapped_column(ForeignKey("canonical_item.id"), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    site_id: Mapped[UUID | None] = mapped_column(nullable=True)

    rfq: Mapped[Rfq] = relationship(back_populates="lines")

    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        UniqueConstraint("rfq_id", "line_no", name="uq_rfq_line_rfq_line_no"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors all persisted RFQ-line fields
        cls,
        *,
        tenant_id: UUID,
        rfq_id: UUID,
        line_no: int,
        canonical_item_id: UUID,
        quantity: Decimal,
        unit: str,
        site_id: UUID | None = None,
    ) -> Self:
        """Build an RFQ line with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            rfq_id=rfq_id,
            line_no=line_no,
            canonical_item_id=canonical_item_id,
            quantity=quantity,
            unit=unit,
            site_id=site_id,
        )


__all__ = ["Rfq", "RfqLine", "RfqStatus"]
