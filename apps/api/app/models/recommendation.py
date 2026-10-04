"""The latest deterministic supplier recommendation per canonical item (#267)."""

from datetime import datetime
from typing import Self
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class Recommendation(TenantMixin, TimestampMixin, Base):
    """One row per item: the latest result, keyed by the hash of its inputs.

    ``result`` is the rendered rule output (reasons, alternatives, evidence
    refs); every number in it came from ``app/rules/recommend.py``.
    ``inputs_hash`` lets a refresh skip rewriting an unchanged result, so
    ``computed_at`` is when the inputs last changed, not when a job last ran.
    """

    __tablename__ = "recommendation"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    canonical_item_id: Mapped[UUID] = mapped_column(
        ForeignKey("canonical_item.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    supplier_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("supplier.id", ondelete="SET NULL"), nullable=True
    )
    result: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    inputs_hash: Mapped[str] = mapped_column(Text, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "status IN ('recommended', 'insufficient_data', 'blocked')",
            name="valid_status",
        ),
        UniqueConstraint("tenant_id", "canonical_item_id", name="uq_recommendation_tenant_item"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors the persisted fields
        cls,
        *,
        tenant_id: UUID,
        canonical_item_id: UUID,
        status: str,
        supplier_id: UUID | None,
        result: dict[str, object],
        inputs_hash: str,
        computed_at: datetime,
    ) -> Self:
        """Build a recommendation row with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            canonical_item_id=canonical_item_id,
            status=status,
            supplier_id=supplier_id,
            result=result,
            inputs_hash=inputs_hash,
            computed_at=computed_at,
        )


__all__ = ["Recommendation"]
