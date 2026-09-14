"""Global recurring-job schedule registry."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Cron(Base):
    """One code-owned schedule and the latest slot the worker evaluated."""

    __tablename__ = "cron"

    # Cron names are the natural key; unlike most Base models this registry has
    # no synthetic UUID column because it is global and code-owned.
    id = None  # type: ignore[assignment]  # natural name primary key replaces Base.id
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    schedule: Mapped[str] = mapped_column(Text, nullable=False)
    tenant_fanout: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    last_slot: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = ["Cron"]
