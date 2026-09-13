"""Tenant sites and legal entities used to scope priced facts."""

from typing import Self
from uuid import UUID

from sqlalchemy import CHAR, Boolean, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7

DEFAULT_SITE_NAME = "Default"
DEFAULT_SITE_COUNTRY = "US"


class Site(TenantMixin, TimestampMixin, Base):
    """A tenant legal entity or delivery location."""

    __tablename__ = "site"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    country: Mapped[str] = mapped_column(CHAR(2), nullable=False)
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    address: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_site_tenant_name"),
        Index(
            "uq_site_tenant_default",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )

    @classmethod
    def new(
        cls,
        *,
        tenant_id: UUID,
        name: str,
        country: str,
        is_default: bool = False,
        address: dict[str, object] | None = None,
    ) -> Self:
        """Build a site with normalized text fields and an application UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            name=name.strip(),
            country=country.upper(),
            is_default=is_default,
            address=address,
        )


__all__ = ["DEFAULT_SITE_COUNTRY", "DEFAULT_SITE_NAME", "Site"]
