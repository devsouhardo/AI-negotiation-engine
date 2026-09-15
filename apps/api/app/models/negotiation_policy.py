"""Tenant-scoped negotiation limits the LLM cannot override.

These are checks applied to model output, not instructions given to a model:
rules/policy.py (#249), rules/risk.py (#250), target validation (#252) and
approval routing (#255) all read this row. It is never rendered into a
prompt or system block.
"""

from decimal import Decimal
from typing import Self
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    Numeric,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class NegotiationPolicy(TenantMixin, TimestampMixin, Base):
    """The single negotiation policy row for one tenant."""

    __tablename__ = "negotiation_policy"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    max_concession_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("12"), server_default="12"
    )
    min_supplier_score: Mapped[int] = mapped_column(
        Integer, nullable=False, default=60, server_default="60"
    )
    spend_high_threshold: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, default=Decimal("25000"), server_default="25000"
    )
    payment_terms_max_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=60, server_default="60"
    )
    allow_volume_commitments: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    allow_contract_changes: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    auto_send_low_risk: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    medium_requires_approval: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_negotiation_policy_tenant_id"),
        CheckConstraint("allow_contract_changes = false", name="contract_changes_mvp_disabled"),
    )

    @classmethod
    def new(cls, tenant_id: UUID) -> Self:
        """Build a defaults row with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            max_concession_pct=Decimal("12"),
            min_supplier_score=60,
            spend_high_threshold=Decimal("25000"),
            payment_terms_max_days=60,
            allow_volume_commitments=False,
            allow_contract_changes=False,
            auto_send_low_risk=True,
            medium_requires_approval=True,
        )


__all__ = ["NegotiationPolicy"]
