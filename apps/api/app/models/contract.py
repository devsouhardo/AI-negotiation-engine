"""Structured contracts and the typed constraints extracted from their clauses."""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Self
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Numeric, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7

if TYPE_CHECKING:
    from app.models.supplier import Supplier


class ConstraintKind(StrEnum):
    """The supported contract clause categories."""

    DATES = "dates"
    PRICING = "pricing"
    MIN_VOLUME = "min_volume"
    PAYMENT_TERMS = "payment_terms"
    RENEWAL = "renewal"
    TERMINATION = "termination"
    EXCLUSIVITY = "exclusivity"
    PRICE_ADJUSTMENT = "price_adjustment"
    CONFIDENTIALITY = "confidentiality"


class Contract(TenantMixin, TimestampMixin, Base):
    """A supplier contract and its effective date range."""

    __tablename__ = "contract"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("supplier.id"), nullable=False)
    document_id: Mapped[UUID | None] = mapped_column(nullable=True)
    reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    effective_at: Mapped[date] = mapped_column(Date, nullable=False)
    expires_at: Mapped[date | None] = mapped_column(Date, nullable=True)

    supplier: Mapped["Supplier"] = relationship("Supplier")
    constraints: Mapped[list["ContractConstraint"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="ContractConstraint.created_at",
    )

    __table_args__ = (
        CheckConstraint(
            "expires_at IS NULL OR expires_at > effective_at",
            name="dates",
        ),
        Index(
            "uq_contract_tenant_supplier_reference",
            "tenant_id",
            "supplier_id",
            "reference",
            unique=True,
            postgresql_where=text("reference IS NOT NULL"),
        ),
        Index("ix_contract_tenant_supplier", "tenant_id", "supplier_id"),
        Index("ix_contract_tenant_expires", "tenant_id", "expires_at"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors all persisted contract fields
        cls,
        *,
        tenant_id: UUID,
        supplier_id: UUID,
        effective_at: date,
        document_id: UUID | None = None,
        reference: str | None = None,
        expires_at: date | None = None,
    ) -> Self:
        """Build a contract with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            supplier_id=supplier_id,
            document_id=document_id,
            reference=reference,
            effective_at=effective_at,
            expires_at=expires_at,
        )


class ContractConstraint(TenantMixin, TimestampMixin, Base):
    """One quoted, structured constraint from a contract."""

    __tablename__ = "contract_constraint"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    contract_id: Mapped[UUID] = mapped_column(
        ForeignKey("contract.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    clause_text: Mapped[str] = mapped_column(Text, nullable=False)
    clause_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    page: Mapped[int | None] = mapped_column(nullable=True)
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    needs_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    contract: Mapped[Contract] = relationship(back_populates="constraints")

    __table_args__ = (
        CheckConstraint(
            "kind IN ('dates', 'pricing', 'min_volume', 'payment_terms', 'renewal', 'termination', "
            "'exclusivity', 'price_adjustment', 'confidentiality')",
            name="valid_kind",
        ),
        CheckConstraint("page IS NULL OR page > 0", name="page"),
        CheckConstraint(
            "extraction_confidence IS NULL OR "
            "(extraction_confidence >= 0 AND extraction_confidence <= 1)",
            name="confidence",
        ),
        Index("ix_contract_constraint_tenant_contract_kind", "tenant_id", "contract_id", "kind"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors all persisted constraint fields
        cls,
        *,
        tenant_id: UUID,
        contract_id: UUID,
        kind: ConstraintKind,
        value: dict[str, object],
        clause_text: str,
        clause_ref: str | None = None,
        page: int | None = None,
        extraction_confidence: Decimal | None = None,
        needs_review: bool = False,
    ) -> Self:
        """Build a constraint with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            contract_id=contract_id,
            kind=kind.value,
            value=value,
            clause_text=clause_text,
            clause_ref=clause_ref,
            page=page,
            extraction_confidence=extraction_confidence,
            needs_review=needs_review,
        )


__all__ = ["ConstraintKind", "Contract", "ContractConstraint"]
