"""Global platform flags set by operators, never by tenants (#260)."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

GATES_PASSED = "GATES_PASSED"


class PlatformFlag(Base):
    """One named platform-wide switch. ``GATES_PASSED`` unlocks autonomy level 3
    and is written only by the production-gates script (#294)."""

    __tablename__ = "platform_flag"

    # Global, code-owned registry keyed by name, like ``cron``: no tenant_id,
    # so it is outside RLS by construction, and no synthetic UUID.
    id = None  # type: ignore[assignment]  # natural name primary key replaces Base.id
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    set_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    set_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


__all__ = ["GATES_PASSED", "PlatformFlag"]
