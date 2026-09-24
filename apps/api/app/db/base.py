"""Declarative SQLAlchemy base types shared by all application models."""

import secrets
import threading
import time
from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from sqlalchemy import DateTime, MetaData, Numeric, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

_UUID7_RANDOM_BITS = 74
_UUID7_RANDOM_MASK = (1 << _UUID7_RANDOM_BITS) - 1
_uuid7_lock = threading.Lock()
_uuid7_state = {"timestamp": -1, "random": -1}


def uuid7() -> UUID:
    """Return a monotonic RFC 9562 version 7 UUID."""

    timestamp = time.time_ns() // 1_000_000
    with _uuid7_lock:
        if timestamp > _uuid7_state["timestamp"]:
            random_bits = secrets.randbits(_UUID7_RANDOM_BITS)
        else:
            timestamp = _uuid7_state["timestamp"]
            random_bits = _uuid7_state["random"] + 1
            if random_bits > _UUID7_RANDOM_MASK:
                timestamp += 1
                random_bits = 0
        _uuid7_state["timestamp"] = timestamp
        _uuid7_state["random"] = random_bits

    value = timestamp << 80
    value |= 0x7 << 76
    value |= (random_bits >> 62) << 64
    value |= 0x2 << 62
    value |= random_bits & ((1 << 62) - 1)
    return UUID(int=value)


class Base(DeclarativeBase):
    """Base class with stable constraint names and an application UUID key."""

    # Fetch server-generated values (updated_at's onupdate) with RETURNING on every flush,
    # so none is left expired: under asyncio a later synchronous read, such as the audit
    # snapshot, cannot lazy-load it.
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012 -- DeclarativeBase types it per instance

    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
        }
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)


class TimestampMixin:
    """UTC timestamps maintained by the database and SQLAlchemy."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class TenantMixin:
    """Columns common to rows protected by tenant RLS."""

    tenant_id: Mapped[UUID] = mapped_column(index=True, nullable=False)


Money = Annotated[Decimal, mapped_column(Numeric(18, 6))]
Quantity = Money
