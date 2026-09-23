"""Per-member digest preference and the record of every digest sent (#268)."""

from datetime import datetime
from typing import Self
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class UserSettings(TenantMixin, TimestampMixin, Base):
    """One member's own settings inside a tenant; today only the digest opt-out."""

    __tablename__ = "user_settings"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), nullable=False)
    digest_opt_out: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_user_settings_member"),)


class DigestSend(TenantMixin, Base):
    """One weekly digest actually handed to Resend: the audit row and the
    guard against a second send for the same member and ISO week."""

    __tablename__ = "digest_send"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), nullable=False)
    week: Mapped[str] = mapped_column(Text, nullable=False)
    message_id: Mapped[str] = mapped_column(Text, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "week", name="uq_digest_send_week"),)

    @classmethod
    def new(cls, *, tenant_id: UUID, user_id: UUID, week: str, message_id: str) -> Self:
        return cls(
            id=uuid7(), tenant_id=tenant_id, user_id=user_id, week=week, message_id=message_id
        )


__all__ = ["DigestSend", "UserSettings"]
