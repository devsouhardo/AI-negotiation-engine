"""Global ECB reference rates and tenant-specific FX overrides."""

from datetime import date
from decimal import Decimal
from typing import Self
from uuid import UUID

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class FxRate(Base):
    """One ECB EUR-based reference rate for a quoted currency and date."""

    __tablename__ = "fx_rate"

    # The date and quote form the natural key for global reference data.
    id = None  # type: ignore[assignment]  # composite primary key replaces Base.id
    rate_date: Mapped[date] = mapped_column(Date, primary_key=True)
    quote: Mapped[str] = mapped_column(CHAR(3), primary_key=True)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)

    __table_args__ = (
        CheckConstraint("quote = upper(quote)", name="valid_quote_currency"),
        CheckConstraint("rate > 0", name="positive_rate"),
    )


class FxOverride(TenantMixin, TimestampMixin, Base):
    """A tenant's manually maintained fallback rate for one currency/date."""

    __tablename__ = "fx_override"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    rate_to_base: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("currency = upper(currency)", name="valid_currency"),
        CheckConstraint("rate_to_base > 0", name="positive_rate_to_base"),
        UniqueConstraint(
            "tenant_id",
            "currency",
            "valid_from",
            name="uq_fx_override_tenant_currency_date",
        ),
        Index(
            "ix_fx_override_tenant_currency_valid_from",
            "tenant_id",
            "currency",
            "valid_from",
        ),
    )

    @classmethod
    def new(
        cls,
        *,
        tenant_id: UUID,
        currency: str,
        rate_to_base: Decimal,
        valid_from: date,
        note: str | None = None,
    ) -> Self:
        """Build an override with normalized currency text and an app UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            currency=currency.upper(),
            rate_to_base=rate_to_base,
            valid_from=valid_from,
            note=note,
        )


__all__ = ["FxOverride", "FxRate"]
