"""AI model calls and the typed tools they request."""

from datetime import datetime
from decimal import Decimal
from typing import Literal, get_args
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

_AGENT_RUN_STATUSES = ("ok", "error", "blocked")

# Which safety check held a blocked run, beside its free-text ``error`` (#796): the
# screen picks the check's name and the button a person needs from this, never
# from the words. Only ``model_refused`` is written by the provider today; the
# others name the checks the seed's runs and older rows (backfilled in 0796) record.
BlockCode = Literal[
    "sender_unverified", "document_instruction", "firewall", "baseline_outlier", "model_refused"
]


class AgentRun(TenantMixin, TimestampMixin, Base):
    """One structured model invocation and its reproducibility metadata."""

    __tablename__ = "agent_run"

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_name: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version: Mapped[str] = mapped_column(Text, nullable=False)
    input_tokens: Mapped[int] = mapped_column(nullable=False)
    output_tokens: Mapped[int] = mapped_column(nullable=False)
    # Null when the model id has no entry in AI_PRICING_JSON (see app/ai/pricing.py).
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject_id: Mapped[UUID | None] = mapped_column(nullable=True)
    duration_ms: Mapped[int] = mapped_column(nullable=False)
    # When the model call started; null on runs written before #796 (created_at stands in).
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    block_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_id: Mapped[str] = mapped_column(Text, nullable=False)
    # Retry accounting only (e.g. {"attempts": 3}); never a place for model output.
    meta: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)

    actions: Mapped[list["AgentAction"]] = relationship(
        back_populates="run",
        passive_deletes=True,
    )

    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(status) for status in _AGENT_RUN_STATUSES)})",
            name="valid_status",
        ),
        CheckConstraint(
            f"block_code IN ({', '.join(repr(code) for code in get_args(BlockCode))})",
            name="valid_block_code",
        ),
        Index("ix_agent_run_tenant_created", "tenant_id", text("created_at DESC")),
        Index("ix_agent_run_tenant_subject", "tenant_id", "subject_type", "subject_id"),
    )


class AgentAction(TenantMixin, Base):
    """One typed tool request, including requests refused by policy.

    ``created_at`` is when the step started; ``duration_ms`` how long it ran, null
    when nothing ran (a request only recorded, or a row from before #796).
    """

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
    duration_ms: Mapped[int | None] = mapped_column(nullable=True)

    run: Mapped[AgentRun] = relationship(back_populates="actions")


__all__ = ["AgentAction", "AgentRun", "BlockCode"]
