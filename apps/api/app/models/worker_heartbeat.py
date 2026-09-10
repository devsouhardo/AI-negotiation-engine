"""Global worker liveness row, upserted by each worker process."""

from datetime import datetime

from sqlalchemy import DateTime, Integer, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class WorkerHeartbeat(TimestampMixin, Base):
    """One row per live worker process. Not tenant-scoped: no RLS policy."""

    __tablename__ = "worker_heartbeat"

    worker_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    running_jobs: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )


__all__ = ["WorkerHeartbeat"]
