"""Postgres-backed background job records."""

from datetime import datetime
from typing import Self
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Index, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, uuid7


class Job(TimestampMixin, Base):
    """One idempotent unit of work claimed by a worker."""

    __tablename__ = "job"

    tenant_id: Mapped[UUID | None] = mapped_column(nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="queued",
        server_default="queued",
    )
    attempts: Mapped[int] = mapped_column(nullable=False, default=0, server_default="0")
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed', 'dead')",
            name="valid_status",
        ),
        Index("ix_job_status_run_at", "status", "run_at"),
        Index("ix_job_name_status", "name", "status"),
    )

    @classmethod
    def new(
        cls,
        *,
        name: str,
        payload: dict[str, object],
        idempotency_key: str,
        tenant_id: UUID | None = None,
        run_at: datetime | None = None,
    ) -> Self:
        """Build a queued job with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            name=name,
            payload=payload,
            idempotency_key=idempotency_key,
            run_at=run_at,
        )


__all__ = ["Job"]
