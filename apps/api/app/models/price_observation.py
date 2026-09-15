"""Append-only observed supplier prices."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Self
from uuid import UUID

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class SourceType(StrEnum):
    """Source row kind for an observed price."""

    INVOICE = "invoice"
    PO = "po"
    QUOTE = "quote"
    CATALOG = "catalog"
    CSV = "csv"


class NormalizationStatus(StrEnum):
    """State of deterministic unit-price normalization."""

    PENDING = "pending"
    NORMALIZED = "normalized"
    UNRESOLVED = "unresolved"


class PriceObservation(TenantMixin, TimestampMixin, Base):
    """One supplier price fact, with only normalization fields mutable later."""

    __tablename__ = "price_observation"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    canonical_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("canonical_item.id"), nullable=True
    )
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("supplier.id"), nullable=False)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[UUID] = mapped_column(nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    quoted_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    quoted_unit: Mapped[str] = mapped_column(Text, nullable=False)
    item_pack_id: Mapped[UUID | None] = mapped_column(ForeignKey("item_pack.id"), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    tax_included: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    freight_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    incoterm: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    site_id: Mapped[UUID | None] = mapped_column(ForeignKey("site.id"), nullable=True, index=True)
    normalized_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    normalization_status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=NormalizationStatus.PENDING.value,
        server_default=NormalizationStatus.PENDING.value,
    )
    normalization_detail: Mapped[dict[str, object]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    assumptions: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    unresolved_reasons: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    confidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stale: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    __table_args__ = (
        CheckConstraint(
            "source_type IN ('invoice', 'po', 'quote', 'catalog', 'csv')",
            name="ck_price_observation_valid_source_type",
        ),
        CheckConstraint(
            "quoted_price >= 0",
            name="ck_price_observation_quoted_price_nonnegative",
        ),
        CheckConstraint(
            "quantity IS NULL OR quantity > 0",
            name="ck_price_observation_quantity_positive",
        ),
        CheckConstraint(
            "currency = upper(currency)",
            name="ck_price_observation_currency_upper",
        ),
        CheckConstraint(
            "tax_rate IS NULL OR (tax_rate >= 0 AND tax_rate <= 1)",
            name="ck_price_observation_tax_rate_fraction",
        ),
        CheckConstraint(
            "incoterm IS NULL OR incoterm IN "
            "('EXW','FCA','CPT','CIP','DAP','DPU','DDP','FAS','FOB','CFR','CIF')",
            name="ck_price_observation_valid_incoterm",
        ),
        CheckConstraint(
            "normalization_status IN ('pending', 'normalized', 'unresolved')",
            name="ck_price_observation_valid_normalization_status",
        ),
        CheckConstraint(
            "confidence IS NULL OR confidence IN ('verified', 'probable', 'unverified')",
            name="confidence_valid",
        ),
        UniqueConstraint(
            "tenant_id",
            "source_type",
            "source_id",
            name="uq_price_observation_source",
        ),
        Index(
            "ix_price_observation_tenant_canonical_item_observed_at",
            "tenant_id",
            "canonical_item_id",
            text("observed_at DESC"),
        ),
        Index(
            "ix_price_observation_tenant_supplier_observed_at",
            "tenant_id",
            "supplier_id",
            text("observed_at DESC"),
        ),
        Index(
            "ix_price_observation_tenant_normalization_status_pending",
            "tenant_id",
            "normalization_status",
            postgresql_where=text("normalization_status = 'pending'"),
        ),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- one argument per persisted observation fact
        cls,
        *,
        tenant_id: UUID,
        canonical_item_id: UUID | None,
        supplier_id: UUID,
        source_type: SourceType | str,
        source_id: UUID,
        observed_at: datetime,
        quoted_price: Decimal,
        quoted_unit: str,
        item_pack_id: UUID | None = None,
        quantity: Decimal | None = None,
        currency: str,
        tax_included: bool | None = None,
        tax_rate: Decimal | None = None,
        freight_amount: Decimal | None = None,
        incoterm: str | None = None,
        payment_terms: str | None = None,
        site_id: UUID | None = None,
    ) -> Self:
        """Build an observation without calculating any normalized price."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            canonical_item_id=canonical_item_id,
            supplier_id=supplier_id,
            source_type=source_type.value if isinstance(source_type, SourceType) else source_type,
            source_id=source_id,
            observed_at=observed_at,
            quoted_price=quoted_price,
            quoted_unit=quoted_unit,
            item_pack_id=item_pack_id,
            quantity=quantity,
            currency=currency,
            tax_included=tax_included,
            tax_rate=tax_rate,
            freight_amount=freight_amount,
            incoterm=incoterm,
            payment_terms=payment_terms,
            site_id=site_id,
        )


__all__ = ["NormalizationStatus", "PriceObservation", "SourceType"]
