"""Tenant-scoped settings chosen during week-one onboarding."""

from datetime import datetime
from typing import Self
from uuid import UUID

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    SmallInteger,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7

DEFAULT_SCORE_WEIGHTS: dict[str, int] = {
    "price": 35,
    "accuracy": 20,
    "responsiveness": 15,
    "compliance": 10,
    "reliability": 15,
    "quote_discipline": 5,
}

DEFAULT_AUTONOMY_LEVEL = 1

DEFAULT_WON_DEFINITION = (
    "Supplier-written confirmation; manual agreed price allowed with buyer evidence"
)


class TenantSettings(TenantMixin, TimestampMixin, Base):
    """The single configuration row for one tenant."""

    __tablename__ = "tenant_settings"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False)
    base_currency: Mapped[str] = mapped_column(
        CHAR(3), nullable=False, default="USD", server_default="USD"
    )
    region: Mapped[str] = mapped_column(Text, nullable=False, default="us", server_default="us")
    timezone: Mapped[str] = mapped_column(Text, nullable=False, default="UTC", server_default="UTC")
    region_locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retention_days: Mapped[int] = mapped_column(nullable=False, default=365, server_default="365")
    tax_default: Mapped[str] = mapped_column(
        Text, nullable=False, default="unknown", server_default="unknown"
    )
    digest_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    autonomy_level: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=DEFAULT_AUTONOMY_LEVEL, server_default="1"
    )
    won_definition: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=DEFAULT_WON_DEFINITION,
        server_default=DEFAULT_WON_DEFINITION,
    )
    single_site: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    compare_across_sites: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    checklist: Mapped[dict[str, str]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    score_weights: Mapped[dict[str, int]] = mapped_column(
        JSONB,
        nullable=False,
        default=DEFAULT_SCORE_WEIGHTS.copy,
        server_default=(
            '{"price": 35, "accuracy": 20, "responsiveness": 15, "compliance": 10, '
            '"reliability": 15, "quote_discipline": 5}'
        ),
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_tenant_settings_tenant_id"),
        CheckConstraint("base_currency ~ '^[A-Z]{3}$'", name="valid_base_currency"),
        CheckConstraint("region IN ('us', 'eu')", name="valid_region"),
        CheckConstraint("retention_days >= 30", name="retention_minimum"),
        CheckConstraint("tax_default IN ('exclusive', 'inclusive', 'unknown')", name="valid_tax"),
        CheckConstraint("autonomy_level BETWEEN 0 AND 3", name="autonomy_mvp_range"),
    )

    @classmethod
    def new(cls, tenant_id: UUID) -> Self:
        """Build a defaults row with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            base_currency="USD",
            region="us",
            timezone="UTC",
            retention_days=365,
            tax_default="unknown",
            digest_enabled=True,
            autonomy_level=DEFAULT_AUTONOMY_LEVEL,
            won_definition=DEFAULT_WON_DEFINITION,
            single_site=True,
            compare_across_sites=False,
            checklist={},
        )


__all__ = [
    "DEFAULT_AUTONOMY_LEVEL",
    "DEFAULT_SCORE_WEIGHTS",
    "DEFAULT_WON_DEFINITION",
    "TenantSettings",
]
