"""Canonical items, supplier packs, and supplier catalog mappings."""

from datetime import datetime
from decimal import Decimal
from typing import Self
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7
from app.models.document import EmbeddingVector
from app.models.supplier import Supplier


class CanonicalItem(TenantMixin, TimestampMixin, Base):
    """An item the tenant buys, expressed in one canonical base unit."""

    __tablename__ = "canonical_item"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    base_unit: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    declared_annual_volume: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(EmbeddingVector(1024), nullable=True)

    packs: Mapped[list["ItemPack"]] = relationship(
        back_populates="canonical_item",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_canonical_item_tenant_category", "tenant_id", "category"),
        Index(
            "ix_canonical_item_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        UniqueConstraint("tenant_id", "name", name="uq_canonical_item_tenant_name"),
    )

    @classmethod
    def new(
        cls,
        *,
        tenant_id: UUID,
        name: str,
        base_unit: str,
        category: str | None = None,
    ) -> Self:
        """Build a canonical item with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            name=name,
            base_unit=base_unit,
            category=category,
        )


class ItemPack(TenantMixin, TimestampMixin, Base):
    """A packaging relationship whose quantity is expressed in base units."""

    __tablename__ = "item_pack"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    canonical_item_id: Mapped[UUID] = mapped_column(
        ForeignKey("canonical_item.id", ondelete="CASCADE"), nullable=False
    )
    pack_name: Mapped[str] = mapped_column(Text, nullable=False)
    units_per_pack: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    confirmed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    confirmed_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    canonical_item: Mapped[CanonicalItem] = relationship(back_populates="packs")

    __table_args__ = (
        CheckConstraint(
            "units_per_pack IS NULL OR units_per_pack > 0",
            name="ck_item_pack_units_per_pack_positive",
        ),
        CheckConstraint(
            "NOT confirmed OR units_per_pack IS NOT NULL",
            name="ck_item_pack_confirmed_has_units",
        ),
        UniqueConstraint(
            "tenant_id",
            "canonical_item_id",
            "pack_name",
            name="uq_item_pack_tenant_canonical_item_pack_name",
        ),
    )

    @classmethod
    def new(
        cls,
        *,
        tenant_id: UUID,
        canonical_item_id: UUID,
        pack_name: str,
        units_per_pack: Decimal | None = None,
    ) -> Self:
        """Build an unconfirmed pack, even when a quantity was supplied."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            canonical_item_id=canonical_item_id,
            pack_name=pack_name,
            units_per_pack=units_per_pack,
        )


class CatalogItem(TenantMixin, TimestampMixin, Base):
    """A supplier SKU or description optionally mapped to a canonical item."""

    __tablename__ = "catalog_item"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("supplier.id"), nullable=False)
    supplier_sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("canonical_item.id"), nullable=True
    )
    item_pack_id: Mapped[UUID | None] = mapped_column(ForeignKey("item_pack.id"), nullable=True)
    match_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    match_method: Mapped[str | None] = mapped_column(Text, nullable=True)

    supplier: Mapped[Supplier] = relationship()
    canonical_item: Mapped[CanonicalItem | None] = relationship()
    item_pack: Mapped[ItemPack | None] = relationship()

    __table_args__ = (
        Index("ix_catalog_item_tenant_canonical_item", "tenant_id", "canonical_item_id"),
        # The import's no-SKU match: lower(description) = :description per supplier.
        Index(
            "ix_catalog_item_tenant_supplier_lower_description",
            "tenant_id",
            "supplier_id",
            func.lower(description),
        ),
        Index(
            "uq_catalog_item_tenant_supplier_sku",
            "tenant_id",
            "supplier_id",
            "supplier_sku",
            unique=True,
            postgresql_where=(supplier_sku.is_not(None)),
        ),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- catalog rows expose the complete persistence shape
        cls,
        *,
        tenant_id: UUID,
        supplier_id: UUID,
        supplier_sku: str | None,
        description: str,
        canonical_item_id: UUID | None = None,
        item_pack_id: UUID | None = None,
    ) -> Self:
        """Build a catalog item with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            supplier_id=supplier_id,
            supplier_sku=supplier_sku,
            description=description,
            canonical_item_id=canonical_item_id,
            item_pack_id=item_pack_id,
        )


__all__ = ["CanonicalItem", "CatalogItem", "ItemPack"]
