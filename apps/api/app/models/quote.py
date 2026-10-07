"""Supplier quotes and the quote lines extracted or entered against them."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Self
from uuid import UUID

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7
from app.models.enums import LineType

if TYPE_CHECKING:
    from app.models.rfq import Rfq


class QuoteStatus(StrEnum):
    """The lifecycle state of a supplier quote."""

    RECEIVED = "received"
    EXTRACTED = "extracted"
    REVIEW = "review"
    SUPERSEDED = "superseded"


class Incoterm(StrEnum):
    """The eleven Incoterm 2020 codes recognised by the ledger."""

    EXW = "EXW"
    FCA = "FCA"
    CPT = "CPT"
    CIP = "CIP"
    DAP = "DAP"
    DPU = "DPU"
    DDP = "DDP"
    FAS = "FAS"
    FOB = "FOB"
    CFR = "CFR"
    CIF = "CIF"


_INCOTERM_VALUES = tuple(code.value for code in Incoterm)


class SupplierQuote(TenantMixin, TimestampMixin, Base):
    """A supplier's quote, received or entered against an optional RFQ."""

    __tablename__ = "supplier_quote"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    rfq_id: Mapped[UUID | None] = mapped_column(ForeignKey("rfq.id"), nullable=True)
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("supplier.id"), nullable=False)
    document_id: Mapped[UUID | None] = mapped_column(nullable=True)
    reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    quoted_at: Mapped[date] = mapped_column(Date, nullable=False)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default=QuoteStatus.RECEIVED.value, server_default="received"
    )

    rfq: Mapped["Rfq | None"] = relationship("Rfq")
    lines: Mapped[list["QuoteLine"]] = relationship(
        back_populates="supplier_quote",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="QuoteLine.line_no",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('received', 'extracted', 'review', 'superseded')",
            name="valid_status",
        ),
        Index(
            "uq_supplier_quote_tenant_supplier_reference",
            "tenant_id",
            "supplier_id",
            "reference",
            unique=True,
            postgresql_where=text("reference IS NOT NULL"),
        ),
        Index("ix_supplier_quote_tenant_rfq", "tenant_id", "rfq_id"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors all persisted supplier-quote fields
        cls,
        *,
        tenant_id: UUID,
        supplier_id: UUID,
        quoted_at: date,
        currency: str,
        rfq_id: UUID | None = None,
        document_id: UUID | None = None,
        reference: str | None = None,
        valid_until: date | None = None,
        status: QuoteStatus = QuoteStatus.RECEIVED,
    ) -> Self:
        """Build a supplier quote with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            rfq_id=rfq_id,
            supplier_id=supplier_id,
            document_id=document_id,
            reference=reference,
            quoted_at=quoted_at,
            valid_until=valid_until,
            currency=currency,
            status=status.value,
        )


class QuoteLine(TenantMixin, TimestampMixin, Base):
    """One priced line on a supplier quote, exactly as the supplier wrote it."""

    __tablename__ = "quote_line"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    supplier_quote_id: Mapped[UUID] = mapped_column(
        ForeignKey("supplier_quote.id", ondelete="CASCADE"), nullable=False
    )
    rfq_line_id: Mapped[UUID | None] = mapped_column(ForeignKey("rfq_line.id"), nullable=True)
    line_no: Mapped[int] = mapped_column(nullable=False)
    line_type: Mapped[str] = mapped_column(
        Text, nullable=False, default=LineType.GOODS.value, server_default="goods"
    )

    supplier_description: Mapped[str] = mapped_column(Text, nullable=False)
    supplier_sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    catalog_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("catalog_item.id"), nullable=True
    )
    canonical_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("canonical_item.id"), nullable=True
    )

    quoted_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    quoted_unit: Mapped[str] = mapped_column(Text, nullable=False)
    pack_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    pack_qty_claimed: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    item_pack_id: Mapped[UUID | None] = mapped_column(ForeignKey("item_pack.id"), nullable=True)

    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    min_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)

    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    tax_included: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)

    freight_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    discount_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    discount_pct: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)

    incoterm: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    site_id: Mapped[UUID | None] = mapped_column(ForeignKey("site.id"), nullable=True, index=True)
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    evidence_document_id: Mapped[UUID | None] = mapped_column(nullable=True)
    evidence_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence_span: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_offsets: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    meta: Mapped[dict[str, object]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )

    normalized_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    unit_price_ex_tax: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    freight_per_unit: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    discount_per_unit: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    fx_rate_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    normalization_status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="pending",
        server_default="pending",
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

    supplier_quote: Mapped[SupplierQuote] = relationship(back_populates="lines")

    __table_args__ = (
        UniqueConstraint(
            "supplier_quote_id", "line_no", name="uq_quote_line_supplier_quote_line_no"
        ),
        CheckConstraint(
            "line_type IN ('goods', 'freight', 'discount', 'tax', 'other')",
            name="valid_line_type",
        ),
        CheckConstraint(
            "tax_rate IS NULL OR (tax_rate >= 0 AND tax_rate <= 1)",
            name="valid_tax_rate",
        ),
        CheckConstraint(
            f"incoterm IS NULL OR incoterm IN {_INCOTERM_VALUES!r}",
            name="valid_incoterm",
        ),
        CheckConstraint(
            "evidence_page IS NULL OR evidence_page > 0", name="evidence_page_positive"
        ),
        CheckConstraint(
            "extraction_confidence IS NULL OR "
            "(extraction_confidence >= 0 AND extraction_confidence <= 1)",
            name="valid_extraction_confidence",
        ),
        CheckConstraint(
            "normalization_status IN ('pending', 'normalized', 'unresolved')",
            name="normalization_status_valid",
        ),
        CheckConstraint(
            "confidence IS NULL OR confidence IN ('verified', 'probable', 'unverified')",
            name="confidence_valid",
        ),
        Index("ix_quote_line_tenant_canonical_item", "tenant_id", "canonical_item_id"),
        Index("ix_quote_line_tenant_supplier_quote", "tenant_id", "supplier_quote_id"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- quote lines expose the complete persistence shape
        cls,
        *,
        tenant_id: UUID,
        supplier_quote_id: UUID,
        line_no: int,
        supplier_description: str,
        quoted_price: Decimal,
        quoted_unit: str,
        currency: str,
        line_type: LineType = LineType.GOODS,
        rfq_line_id: UUID | None = None,
        supplier_sku: str | None = None,
        catalog_item_id: UUID | None = None,
        canonical_item_id: UUID | None = None,
        pack_name: str | None = None,
        pack_qty_claimed: Decimal | None = None,
        item_pack_id: UUID | None = None,
        quantity: Decimal | None = None,
        min_quantity: Decimal | None = None,
        tax_included: bool | None = None,
        tax_rate: Decimal | None = None,
        freight_amount: Decimal | None = None,
        discount_amount: Decimal | None = None,
        discount_pct: Decimal | None = None,
        incoterm: str | None = None,
        payment_terms: str | None = None,
        site_id: UUID | None = None,
        effective_date: date | None = None,
        evidence_document_id: UUID | None = None,
        evidence_page: int | None = None,
        evidence_span: str | None = None,
        evidence_offsets: dict[str, object] | None = None,
        extraction_confidence: Decimal | None = None,
        meta: dict[str, object] | None = None,
    ) -> Self:
        """Build a quote line with an application-generated UUID.

        Every field the product plan requires a canonical-item mapping to
        carry is accepted here exactly as the supplier wrote it: no
        normalization, no currency conversion, no per-unit computation.
        """

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            supplier_quote_id=supplier_quote_id,
            rfq_line_id=rfq_line_id,
            line_no=line_no,
            line_type=line_type.value,
            supplier_description=supplier_description,
            supplier_sku=supplier_sku,
            catalog_item_id=catalog_item_id,
            canonical_item_id=canonical_item_id,
            quoted_price=quoted_price,
            quoted_unit=quoted_unit,
            pack_name=pack_name,
            pack_qty_claimed=pack_qty_claimed,
            item_pack_id=item_pack_id,
            quantity=quantity,
            min_quantity=min_quantity,
            currency=currency,
            tax_included=tax_included,
            tax_rate=tax_rate,
            freight_amount=freight_amount,
            discount_amount=discount_amount,
            discount_pct=discount_pct,
            incoterm=incoterm,
            payment_terms=payment_terms,
            site_id=site_id,
            effective_date=effective_date,
            evidence_document_id=evidence_document_id,
            evidence_page=evidence_page,
            evidence_span=evidence_span,
            evidence_offsets=evidence_offsets,
            extraction_confidence=extraction_confidence,
            meta=meta or {},
        )


__all__ = ["Incoterm", "QuoteLine", "QuoteStatus", "SupplierQuote"]
