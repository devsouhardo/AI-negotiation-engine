"""One idempotent tabular-import execution and its per-row outcomes."""

from datetime import datetime
from enum import StrEnum
from typing import Self
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class ImportStatus(StrEnum):
    """Lifecycle states for one import run."""

    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ImportRowOutcome(StrEnum):
    """What happened to one source row during an import run."""

    INSERTED = "inserted"
    UPDATED = "updated"
    SKIPPED = "skipped"
    REJECTED = "rejected"


class ImportRun(TenantMixin, TimestampMixin, Base):
    """One execution of a saved mapping against one document."""

    __tablename__ = "import_run"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(ForeignKey("document.id"), nullable=False)
    mapping_id: Mapped[UUID] = mapped_column(ForeignKey("import_mapping.id"), nullable=False)
    job_id: Mapped[UUID | None] = mapped_column(ForeignKey("job.id"), nullable=True)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=ImportStatus.QUEUED.value,
        server_default=ImportStatus.QUEUED.value,
    )
    rows_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    rows: Mapped[list["ImportRow"]] = relationship(
        back_populates="import_run",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed')",
            name="valid_status",
        ),
        Index("ix_import_run_tenant_document_mapping", "tenant_id", "document_id", "mapping_id"),
        Index("ix_import_run_tenant_status", "tenant_id", "status"),
    )

    @classmethod
    def new(
        cls,
        *,
        tenant_id: UUID,
        document_id: UUID,
        mapping_id: UUID,
        job_id: UUID | None = None,
    ) -> Self:
        """Build a queued import run with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            document_id=document_id,
            mapping_id=mapping_id,
            job_id=job_id,
            status=ImportStatus.QUEUED.value,
        )


class ImportRow(TenantMixin, TimestampMixin, Base):
    """The outcome of one source row processed by an import run.

    ``mapping_id`` is denormalized from the owning run so the dedup unique
    index below can compare rows across separate runs of the same mapping
    without a join: a re-imported file must skip a row whose hash was already
    recorded successfully, no matter which run recorded it.
    """

    __tablename__ = "import_row"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    import_run_id: Mapped[UUID] = mapped_column(
        ForeignKey("import_run.id", ondelete="CASCADE"), nullable=False
    )
    mapping_id: Mapped[UUID] = mapped_column(ForeignKey("import_mapping.id"), nullable=False)
    row_index: Mapped[int] = mapped_column(Integer, nullable=False)
    row_hash: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    entity_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    entity_id: Mapped[UUID | None] = mapped_column(nullable=True)

    import_run: Mapped[ImportRun] = relationship(back_populates="rows")

    __table_args__ = (
        CheckConstraint(
            "outcome IN ('inserted', 'updated', 'skipped', 'rejected')",
            name="valid_outcome",
        ),
        Index(
            "uq_import_row_tenant_mapping_hash_active",
            "tenant_id",
            "mapping_id",
            "row_hash",
            unique=True,
            postgresql_where=(outcome != "rejected"),
        ),
        UniqueConstraint(
            "import_run_id",
            "row_index",
            name="uq_import_row_run_row_index",
        ),
        Index("ix_import_row_tenant_run", "tenant_id", "import_run_id"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- one keyword per persisted row-outcome field
        cls,
        *,
        id: UUID | None = None,
        tenant_id: UUID,
        import_run_id: UUID,
        mapping_id: UUID,
        row_index: int,
        row_hash: str,
        outcome: ImportRowOutcome | str,
        reason: str | None = None,
        entity_type: str | None = None,
        entity_id: UUID | None = None,
    ) -> Self:
        """Build a row outcome, optionally reusing an id minted before the row applied."""

        return cls(
            id=id if id is not None else uuid7(),
            tenant_id=tenant_id,
            import_run_id=import_run_id,
            mapping_id=mapping_id,
            row_index=row_index,
            row_hash=row_hash,
            outcome=outcome.value if isinstance(outcome, ImportRowOutcome) else outcome,
            reason=reason,
            entity_type=entity_type,
            entity_id=entity_id,
        )


__all__ = ["ImportRow", "ImportRowOutcome", "ImportRun", "ImportStatus"]
