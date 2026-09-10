"""AI model calls and the typed tools they request."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TenantMixin, TimestampMixin

_AGENT_RUN_KINDS = (
    "extract_quote",
    "classify_document",
    "draft_ask",
    "classify_reply",
    "match_item",
    "extract_contract",
)
_AGENT_RUN_STATUSES = ("ok", "error", "blocked")


class AgentRun(TenantMixin, TimestampMixin, Base):
    """One structured model invocation and its reproducibility metadata."""

    __tablename__ = "agent_run"

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_name: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version: Mapped[str] = mapped_column(Text, nullable=False)
    input_tokens: Mapped[int] = mapped_column(nullable=False)
    output_tokens: Mapped[int] = mapped_column(nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject_id: Mapped[UUID | None] = mapped_column(nullable=True)
    duration_ms: Mapped[int] = mapped_column(nullable=False)
    request_id: Mapped[str] = mapped_column(Text, nullable=False)

    actions: Mapped[list["AgentAction"]] = relationship(
        back_populates="run",
        passive_deletes=True,
    )

    __table_args__ = (
        CheckConstraint(
            f"kind IN ({', '.join(repr(kind) for kind in _AGENT_RUN_KINDS)})",
            name="valid_kind",
        ),
        CheckConstraint(
            f"status IN ({', '.join(repr(status) for status in _AGENT_RUN_STATUSES)})",
            name="valid_status",
        ),
        Index("ix_agent_run_tenant_created", "tenant_id", text("created_at DESC")),
        Index("ix_agent_run_tenant_subject", "tenant_id", "subject_type", "subject_id"),
    )


class AgentAction(TenantMixin, Base):
    """One typed tool request, including requests refused by policy."""

    __tablename__ = "agent_action"

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_run.id", ondelete="CASCADE"),
        nullable=False,
    )
    tool: Mapped[str] = mapped_column(Text, nullable=False)
    input: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    output: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    run: Mapped[AgentRun] = relationship(back_populates="actions")


__all__ = ["AgentAction", "AgentRun"]
