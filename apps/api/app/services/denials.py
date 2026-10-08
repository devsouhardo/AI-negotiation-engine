"""Write audit rows for refused requests in a transaction of their own (#590).

A denial is followed by an exception (403/409) that rolls back the caller's
transaction, so the row cannot ride in it. It is written through a fresh session
on the caller's bind.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import uuid7
from app.db.engine import get_engine
from app.db.guard import current_tenant_id
from app.db.tenant import with_tenant
from app.logging import get_logger
from app.services.audit import audit

if TYPE_CHECKING:
    from uuid import UUID

    from fastapi import Request

    from app.auth.principal import Principal

_DEDUPE_WINDOW_SECONDS = 60
_DEDUPE_MAX_KEYS = 10_000
_recent: dict[tuple[str, ...], int] = {}  # key -> minute bucket written
_now = time.time


def route_of(request: Request) -> str:
    """'GET /negotiations/{negotiation_id}/target': the route template, not the raw path."""
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path[:200]
    return f"{request.method} {path}"


async def _write(  # noqa: PLR0913 -- same keyword set as record_denial
    session: AsyncSession,
    *,
    action: str,
    tenant_id: UUID | None,
    actor: Principal | None,
    entity_type: str,
    entity_id: UUID | None,
    details: dict[str, object],
) -> None:
    bind = session.bind or get_engine()
    async with AsyncSession(
        bind=bind,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    ) as side:
        token = current_tenant_id.set(None)
        try:
            if tenant_id is not None:
                async with with_tenant(side, tenant_id):
                    await audit(
                        side,
                        action=action,
                        entity_type=entity_type,
                        entity_id=entity_id,
                        after=details,
                        actor=actor,
                    )
            else:
                guard_token = current_tenant_id.set(uuid7())
                try:
                    async with side.begin():
                        await side.execute(text("SELECT set_config('app.tenant_id', '', true)"))
                        row = await audit(
                            side,
                            action=action,
                            entity_type=entity_type,
                            entity_id=entity_id,
                            after=details,
                            actor=None,
                            global_row=True,
                        )
                        row.actor_type = "user"
                        await side.flush()
                finally:
                    current_tenant_id.reset(guard_token)
        finally:
            current_tenant_id.reset(token)


async def record_denial(  # noqa: PLR0913
    session: AsyncSession,
    *,
    action: str,
    tenant_id: UUID | None,
    actor: Principal | None,
    entity_type: str,
    entity_id: UUID | None,
    details: dict[str, object],
    dedupe_key: tuple[str, ...] | None = None,
) -> None:
    """Record an audit row for a denied request or policy refusal.

    Deduplication is in-process per minute bucket: up to N workers write at most
    N rows per key per minute. A failed write logs and fails open without raising.
    """
    bucket: int | None = None
    if dedupe_key is not None:
        bucket = int(_now()) // _DEDUPE_WINDOW_SECONDS
        if _recent.get(dedupe_key) == bucket:
            return

    try:
        await _write(
            session,
            action=action,
            tenant_id=tenant_id,
            actor=actor,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details,
        )
    except Exception:
        get_logger().error("denial audit write failed", action=action, exc_info=True)
        return

    if dedupe_key is not None and bucket is not None:
        _recent[dedupe_key] = bucket
        if len(_recent) > _DEDUPE_MAX_KEYS:
            _recent.clear()


__all__ = ["record_denial", "route_of"]
