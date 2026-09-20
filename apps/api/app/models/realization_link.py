"""Idempotency record: one row per observation that has proven one savings event."""

from typing import Self
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7
from app.models.price_observation import SourceType


class RealizationLink(TenantMixin, TimestampMixin, Base):
    """Links one invoice or PO observation to the savings event it realized.

    The unique constraint on ``(event_id, observation_id)`` is the whole
    idempotency guarantee (#265): a re-run of the matcher over the same
    observation is a no-op, never a second accumulation.
    """

    __tablename__ = "realization_link"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    event_id: Mapped[UUID] = mapped_column(ForeignKey("savings_event.id"), nullable=False)
    observation_id: Mapped[UUID] = mapped_column(ForeignKey("price_observation.id"), nullable=False)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "source_type IN ('invoice', 'po')",
            name="valid_source_type",
        ),
        UniqueConstraint(
            "event_id", "observation_id", name="uq_realization_link_event_observation"
        ),
        Index("ix_realization_link_tenant_event", "tenant_id", "event_id"),
    )

    @classmethod
    def new(
        cls,
        *,
        tenant_id: UUID,
        event_id: UUID,
        observation_id: UUID,
        source_type: SourceType | str,
    ) -> Self:
        """Build one realization link with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            event_id=event_id,
            observation_id=observation_id,
            source_type=source_type.value if isinstance(source_type, SourceType) else source_type,
        )


__all__ = ["RealizationLink"]
