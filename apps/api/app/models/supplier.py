"""Supplier and supplier-contact persistence models."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Self
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class ContactSource(StrEnum):
    """The source from which a supplier contact was learned."""

    MANUAL = "manual"
    EMAIL = "email"
    CSV = "csv"
    GRAPH = "graph"
    INBOUND = "inbound"


class Supplier(TenantMixin, TimestampMixin, Base):
    """A tenant's supplier record."""

    __tablename__ = "supplier"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[str] = mapped_column(Text, nullable=False)
    do_not_cite: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    contacts: Mapped[list["SupplierContact"]] = relationship(
        back_populates="supplier",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_supplier_tenant_name", "tenant_id", "name"),
        CheckConstraint("score BETWEEN 0 AND 100", name="valid_score"),
        UniqueConstraint(
            "tenant_id",
            "normalized_name",
            name="uq_supplier_tenant_normalized_name",
        ),
    )

    @classmethod
    def new(
        cls,
        *,
        tenant_id: UUID,
        name: str,
        normalized_name: str,
        do_not_cite: bool = True,
        notes: str | None = None,
    ) -> Self:
        """Build a supplier with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            name=name,
            normalized_name=normalized_name,
            do_not_cite=do_not_cite,
            notes=notes,
        )


class SupplierContact(TenantMixin, TimestampMixin, Base):
    """A contact address associated with a supplier."""

    __tablename__ = "supplier_contact"

    supplier_id: Mapped[UUID] = mapped_column(
        ForeignKey("supplier.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(
        Text, nullable=False, default=ContactSource.MANUAL.value, server_default="manual"
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    seen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    supplier: Mapped[Supplier] = relationship(back_populates="contacts")

    __table_args__ = (
        Index("ix_supplier_contact_tenant_email", "tenant_id", "email"),
        CheckConstraint(
            "source IN ('manual', 'email', 'csv', 'graph', 'inbound')",
            name="valid_source",
        ),
        UniqueConstraint(
            "tenant_id",
            "supplier_id",
            "email",
            name="uq_supplier_contact_tenant_supplier_email",
        ),
    )

    @classmethod
    def new(
        cls,
        *,
        tenant_id: UUID,
        supplier_id: UUID,
        email: str,
        name: str | None = None,
        source: ContactSource = ContactSource.MANUAL,
    ) -> Self:
        """Build a supplier contact with normalized email and generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            supplier_id=supplier_id,
            email=email.strip().lower(),
            name=name,
            source=source.value,
        )


__all__ = ["ContactSource", "Supplier", "SupplierContact"]
