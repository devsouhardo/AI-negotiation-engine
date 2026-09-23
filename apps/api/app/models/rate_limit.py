"""Postgres-backed token buckets for the rate-limit middleware.

Not tenant-scoped: no RLS policy. ``bucket_key`` already encodes the scope
(``tenant:<org_id>`` or ``ip:<address>``) as an opaque string, and the
middleware that owns this table runs ahead of ``with_tenant`` -- before a
request's tenant is even known for an unauthenticated caller -- so there is
no tenant context to scope a policy against.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Numeric, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RateLimit(Base):
    """One token bucket, keyed by tenant id or client IP."""

    __tablename__ = "rate_limit"

    bucket_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    tokens: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


__all__ = ["RateLimit"]
