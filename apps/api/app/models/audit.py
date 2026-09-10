"""Immutable, tenant-scoped audit records."""

from datetime import datetime
from typing import Self
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Index, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, uuid7


class AuditLog(TenantMixin, Base):
    """One append-only record of a mutation or agent event."""

    __tablename__ = "audit_log"

    actor_type: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(nullable=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[UUID | None] = mapped_column(nullable=True)
    before: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    after: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    request_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_id: Mapped[UUID | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "actor_type IN ('user', 'agent', 'system')",
            name="valid_actor_type",
        ),
        Index(
            "ix_audit_log_tenant_entity_created",
            "tenant_id",
            "entity_type",
            "entity_id",
            created_at.desc(),
        ),
        Index("ix_audit_log_tenant_created", "tenant_id", created_at.desc()),
    )

    @classmethod
    def new(cls, tenant_id: UUID, **values: object) -> Self:
        """Build an audit row with a generated id for callers that need it early."""

        return cls(id=uuid7(), tenant_id=tenant_id, **values)
