"""Immutable, tenant-scoped audit records."""

from datetime import datetime
from typing import Self
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Index, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, uuid7


class AuditLog(Base):
    """One append-only record of a mutation or agent event.

    Declares ``tenant_id`` itself rather than through ``TenantMixin``: unlike
    every other tenant-scoped table, this one is nullable, so a global job (no
    tenant of its own) can still record a ``job.failed``/``job.dead`` row; see
    the RLS policy in ``0194_audit_log_tenant_nullable`` for how that stays
    fail-closed. ``app.db.guard.tenant_tables()`` only looks for a
    ``tenant_id`` column, so this table is still guard- and RLS-protected the
    same as any ``TenantMixin`` table.
    """

    __tablename__ = "audit_log"

    tenant_id: Mapped[UUID | None] = mapped_column(index=True, nullable=True)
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
    def new(cls, tenant_id: UUID | None, **values: object) -> Self:
        """Build an audit row with a generated id for callers that need it early.

        ``tenant_id`` may be ``None`` for a global (non-tenant) audit row.
        """

        return cls(id=uuid7(), tenant_id=tenant_id, **values)
