"""Tenant export tracking and the global deletion audit record."""

from datetime import datetime
from typing import Self
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class TenantExport(TenantMixin, TimestampMixin, Base):
    """One generated archive and the metadata needed to gate deletion."""

    __tablename__ = "tenant_export"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="queued", server_default="queued"
    )
    storage_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    manifest_sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    row_counts: Mapped[dict[str, int] | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="valid_status",
        ),
    )

    @classmethod
    def new(cls, tenant_id: UUID) -> Self:
        """Build a queued export row with an application-generated UUID."""

        return cls(id=uuid7(), tenant_id=tenant_id, status="queued")


class TenantDeletionLog(Base):
    """Global record retained after a tenant and its scoped rows are removed."""

    __tablename__ = "tenant_deletion_log"

    tenant_slug: Mapped[str] = mapped_column(Text, nullable=False)
    row_counts: Mapped[dict[str, int]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    object_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    actor_id: Mapped[UUID | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    @classmethod
    def new(
        cls,
        *,
        tenant_slug: str,
        row_counts: dict[str, int],
        object_count: int,
        actor_id: UUID | None,
    ) -> Self:
        """Build the final global deletion record."""

        return cls(
            id=uuid7(),
            tenant_slug=tenant_slug,
            row_counts=row_counts,
            object_count=object_count,
            actor_id=actor_id,
        )


__all__ = ["TenantDeletionLog", "TenantExport"]
