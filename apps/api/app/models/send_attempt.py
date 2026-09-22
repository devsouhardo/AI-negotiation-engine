"""Records of one attempt to hand a supplier message to its send path.

One row per idempotency key (``send:<negotiation_id>:<round>``): the unique
constraint on ``idempotency_key`` is the whole "never a second effect"
guarantee that ``app.tools.send`` relies on.
"""

from typing import Self
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class SendAttempt(TenantMixin, TimestampMixin, Base):
    """One send attempt for one negotiation message."""

    __tablename__ = "send_attempt"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("negotiation_message.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(
        Text, nullable=False, default="mailto", server_default="mailto"
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="drafted", server_default="drafted"
    )
    external_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("mode IN ('mailto')", name="valid_mode"),
        CheckConstraint("status IN ('drafted', 'sent', 'failed')", name="valid_status"),
        UniqueConstraint("idempotency_key", name="uq_send_attempt_idempotency_key"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors persisted send-attempt fields
        cls,
        *,
        tenant_id: UUID,
        message_id: UUID,
        idempotency_key: str,
        mode: str = "mailto",
        status: str = "drafted",
        external_id: str | None = None,
        error: str | None = None,
    ) -> Self:
        """Build a send attempt with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            message_id=message_id,
            idempotency_key=idempotency_key,
            mode=mode,
            status=status,
            external_id=external_id,
            error=error,
        )


__all__ = ["SendAttempt"]
