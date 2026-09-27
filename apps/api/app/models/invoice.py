"""Invoice and invoice-line persistence models."""

from datetime import date
from decimal import Decimal
from typing import Self
from uuid import UUID

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    desc,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7
from app.models.enums import LineType
from app.models.item import CatalogItem
from app.models.supplier import Supplier


class Invoice(TenantMixin, TimestampMixin, Base):
    """A supplier invoice recorded for a tenant."""

    __tablename__ = "invoice"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("supplier.id"), nullable=False)
    invoice_number: Mapped[str] = mapped_column(Text, nullable=False)
    issued_at: Mapped[date] = mapped_column(Date, nullable=False)
    paid_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    document_id: Mapped[UUID | None] = mapped_column(nullable=True)

    supplier: Mapped[Supplier] = relationship()
    lines: Mapped[list["InvoiceLine"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="InvoiceLine.line_no",
    )

    __table_args__ = (
        CheckConstraint(
            "paid_at IS NULL OR paid_at >= issued_at",
            name="paid_at_after_issued",
        ),
        UniqueConstraint(
            "tenant_id",
            "supplier_id",
            "invoice_number",
            name="uq_invoice_tenant_supplier_number",
        ),
        Index(
            "ix_invoice_tenant_supplier_issued_at",
            "tenant_id",
            "supplier_id",
            desc("issued_at"),
        ),
        Index("ix_invoice_tenant_issued_at", "tenant_id", desc("issued_at")),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- invoice exposes the complete persistence shape
        cls,
        *,
        tenant_id: UUID,
        supplier_id: UUID,
        invoice_number: str,
        issued_at: date,
        currency: str,
        document_id: UUID | None = None,
    ) -> Self:
        """Build an invoice with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            supplier_id=supplier_id,
            invoice_number=invoice_number,
            issued_at=issued_at,
            currency=currency,
            document_id=document_id,
        )


class InvoiceLine(TenantMixin, TimestampMixin, Base):
    """One classified monetary line belonging to an invoice."""

    __tablename__ = "invoice_line"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    invoice_id: Mapped[UUID] = mapped_column(
        ForeignKey("invoice.id", ondelete="CASCADE"), nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    catalog_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("catalog_item.id"), nullable=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    line_type: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=LineType.GOODS.value,
        server_default="'goods'",
    )
    tax_included: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    site_id: Mapped[UUID | None] = mapped_column(ForeignKey("site.id"), nullable=True, index=True)
    meta: Mapped[dict[str, object]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )

    invoice: Mapped[Invoice] = relationship(back_populates="lines")
    catalog_item: Mapped[CatalogItem | None] = relationship()

    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(
            "line_type IN ('goods', 'freight', 'discount', 'tax', 'other')",
            name="valid_type",
        ),
        CheckConstraint(
            "(line_type = 'discount' AND unit_price <= 0) "
            "OR (line_type <> 'discount' AND unit_price >= 0)",
            name="sign",
        ),
        CheckConstraint(
            "tax_rate IS NULL OR (tax_rate >= 0 AND tax_rate <= 1)",
            name="tax_rate",
        ),
        UniqueConstraint(
            "invoice_id",
            "line_no",
            name="uq_invoice_line_invoice_line_no",
        ),
        Index("ix_invoice_line_tenant_catalog_item", "tenant_id", "catalog_item_id"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- invoice lines expose the complete persistence shape
        cls,
        *,
        tenant_id: UUID,
        invoice_id: UUID,
        line_no: int,
        description: str,
        quantity: Decimal,
        unit: str,
        unit_price: Decimal,
        line_type: LineType = LineType.GOODS,
        catalog_item_id: UUID | None = None,
        tax_included: bool | None = None,
        tax_rate: Decimal | None = None,
        site_id: UUID | None = None,
        meta: dict[str, object] | None = None,
    ) -> Self:
        """Build an invoice line with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            invoice_id=invoice_id,
            line_no=line_no,
            catalog_item_id=catalog_item_id,
            description=description,
            quantity=quantity,
            unit=unit,
            unit_price=unit_price,
            line_type=line_type.value,
            tax_included=tax_included,
            tax_rate=tax_rate,
            site_id=site_id,
            meta=meta or {},
        )


__all__ = ["Invoice", "InvoiceLine"]
