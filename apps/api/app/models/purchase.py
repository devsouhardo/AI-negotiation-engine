"""Purchase requests and purchase orders in the procurement ledger."""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Self
from uuid import UUID

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7

if TYPE_CHECKING:
    from app.models.item import CanonicalItem, CatalogItem
    from app.models.supplier import Supplier
    from app.models.tenant import AppUser


class PurchaseRequestStatus(StrEnum):
    """Lifecycle states for a buyer's purchase request."""

    DRAFT = "draft"
    OPEN = "open"
    RFQ_SENT = "rfq_sent"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class PurchaseRequest(TenantMixin, TimestampMixin, Base):
    """A tenant's request for goods or services."""

    __tablename__ = "purchase_request"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    requester_user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), nullable=False)
    needed_by: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=PurchaseRequestStatus.DRAFT.value,
        server_default=PurchaseRequestStatus.DRAFT.value,
    )

    requester: Mapped["AppUser"] = relationship()
    lines: Mapped[list["PurchaseRequestLine"]] = relationship(
        back_populates="purchase_request",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="PurchaseRequestLine.line_no",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'open', 'rfq_sent', 'closed', 'cancelled')",
            name="valid_status",
        ),
        Index("ix_purchase_request_tenant_status", "tenant_id", "status"),
    )

    @classmethod
    def new(
        cls,
        *,
        tenant_id: UUID,
        requester_user_id: UUID,
        needed_by: date | None = None,
        notes: str | None = None,
    ) -> Self:
        """Build a draft purchase request with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            requester_user_id=requester_user_id,
            needed_by=needed_by,
            notes=notes,
            status=PurchaseRequestStatus.DRAFT.value,
        )


class PurchaseRequestLine(TenantMixin, TimestampMixin, Base):
    """One requested item or free-text requirement."""

    __tablename__ = "purchase_request_line"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    purchase_request_id: Mapped[UUID] = mapped_column(
        ForeignKey("purchase_request.id", ondelete="CASCADE"), nullable=False
    )
    line_no: Mapped[int] = mapped_column(nullable=False)
    canonical_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("canonical_item.id"), nullable=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    site_id: Mapped[UUID | None] = mapped_column(nullable=True)

    purchase_request: Mapped[PurchaseRequest] = relationship(back_populates="lines")
    canonical_item: Mapped["CanonicalItem | None"] = relationship()

    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        UniqueConstraint(
            "purchase_request_id",
            "line_no",
            name="uq_purchase_request_line_request_line_no",
        ),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- line constructor mirrors persisted line fields
        cls,
        *,
        tenant_id: UUID,
        purchase_request_id: UUID,
        line_no: int,
        canonical_item_id: UUID | None,
        description: str,
        quantity: Decimal,
        unit: str,
        site_id: UUID | None = None,
    ) -> Self:
        """Build a request line with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            purchase_request_id=purchase_request_id,
            line_no=line_no,
            canonical_item_id=canonical_item_id,
            description=description,
            quantity=quantity,
            unit=unit,
            site_id=site_id,
        )


class PurchaseOrder(TenantMixin, TimestampMixin, Base):
    """A supplier order recorded in the procurement ledger."""

    __tablename__ = "purchase_order"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("supplier.id"), nullable=False)
    po_number: Mapped[str] = mapped_column(Text, nullable=False)
    ordered_at: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    site_id: Mapped[UUID | None] = mapped_column(nullable=True)
    source_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)

    supplier: Mapped["Supplier"] = relationship()
    lines: Mapped[list["PurchaseOrderLine"]] = relationship(
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="PurchaseOrderLine.line_no",
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "po_number", name="uq_purchase_order_tenant_number"),
        Index(
            "ix_purchase_order_tenant_supplier_ordered_at",
            "tenant_id",
            "supplier_id",
            text("ordered_at DESC"),
        ),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors persisted order fields
        cls,
        *,
        tenant_id: UUID,
        supplier_id: UUID,
        po_number: str,
        ordered_at: date,
        currency: str,
        source_hash: str,
        site_id: UUID | None = None,
    ) -> Self:
        """Build a purchase order with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            supplier_id=supplier_id,
            po_number=po_number,
            ordered_at=ordered_at,
            currency=currency,
            site_id=site_id,
            source_hash=source_hash,
        )


class PurchaseOrderLine(TenantMixin, TimestampMixin, Base):
    """One priced line on a purchase order."""

    __tablename__ = "purchase_order_line"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    purchase_order_id: Mapped[UUID] = mapped_column(
        ForeignKey("purchase_order.id", ondelete="CASCADE"), nullable=False
    )
    line_no: Mapped[int] = mapped_column(nullable=False)
    catalog_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("catalog_item.id"), nullable=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    tax_included: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    site_id: Mapped[UUID | None] = mapped_column(ForeignKey("site.id"), nullable=True, index=True)

    purchase_order: Mapped[PurchaseOrder] = relationship(back_populates="lines")
    catalog_item: Mapped["CatalogItem | None"] = relationship()

    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(
            "tax_rate IS NULL OR (tax_rate >= 0 AND tax_rate <= 1)",
            name="tax_rate_valid",
        ),
        UniqueConstraint(
            "purchase_order_id",
            "line_no",
            name="uq_purchase_order_line_order_line_no",
        ),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- line constructor mirrors persisted line fields
        cls,
        *,
        tenant_id: UUID,
        purchase_order_id: UUID,
        line_no: int,
        catalog_item_id: UUID | None,
        description: str,
        quantity: Decimal,
        unit: str,
        unit_price: Decimal,
        tax_included: bool | None = None,
        tax_rate: Decimal | None = None,
        site_id: UUID | None = None,
    ) -> Self:
        """Build an order line with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            purchase_order_id=purchase_order_id,
            line_no=line_no,
            catalog_item_id=catalog_item_id,
            description=description,
            quantity=quantity,
            unit=unit,
            unit_price=unit_price,
            tax_included=tax_included,
            tax_rate=tax_rate,
            site_id=site_id,
        )


__all__ = [
    "PurchaseOrder",
    "PurchaseOrderLine",
    "PurchaseRequest",
    "PurchaseRequestLine",
    "PurchaseRequestStatus",
]
