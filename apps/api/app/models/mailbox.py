"""A buyer mailbox connected through Nylas."""

from datetime import datetime
from enum import StrEnum
from typing import Self
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7

__all__ = ["MailboxConnection", "MailboxStatus"]


class MailboxStatus(StrEnum):
    """Whether APRON can still read this mailbox."""

    CONNECTED = "connected"
    ERROR = "error"
    REVOKED = "revoked"


class MailboxConnection(TenantMixin, TimestampMixin, Base):
    """One buyer mailbox APRON reads, identified by its Nylas grant.

    APRON stores no provider tokens. On Nylas's Shared Google App the OAuth
    grant lives with Nylas, and ``grant_id`` is the only handle APRON keeps.
    ``cursor`` is Nylas's own page token, so incremental sync resumes exactly
    where the last run stopped instead of rescanning the folder.
    """

    __tablename__ = "mailbox_connection"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    grant_id: Mapped[str] = mapped_column(Text, nullable=False)
    email_address: Mapped[str] = mapped_column(Text, nullable=False)
    folder_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    folder_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=MailboxStatus.CONNECTED.value,
        server_default=MailboxStatus.CONNECTED.value,
    )
    cursor: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "grant_id", name="uq_mailbox_connection_tenant_grant"),
        CheckConstraint(
            "provider IN ('google', 'microsoft', 'imap')",
            name="valid_provider",
        ),
        CheckConstraint(
            "status IN ('connected', 'error', 'revoked')",
            name="valid_status",
        ),
        Index("ix_mailbox_connection_tenant_status", "tenant_id", "status"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- one keyword per stored column
        cls,
        *,
        tenant_id: UUID,
        provider: str,
        grant_id: str,
        email_address: str,
        folder_id: str | None = None,
        folder_name: str | None = None,
    ) -> Self:
        """Build a connected mailbox with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            provider=provider,
            grant_id=grant_id,
            email_address=email_address.strip().lower(),
            folder_id=folder_id,
            folder_name=folder_name,
            status=MailboxStatus.CONNECTED.value,
        )
