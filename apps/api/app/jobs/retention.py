"""Scheduled tenant retention sweep for raw document objects."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.guard import current_tenant_id
from app.db.tenant import with_tenant
from app.integrations.storage import Storage, get_storage
from app.jobs.queue import enqueue
from app.jobs.registry import job
from app.logging import get_logger
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.services.retention import purge, select_expired

_BATCH_SIZE = 200


def _payload_uuid(payload: dict[str, object], key: str) -> UUID | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"retention payload {key} must be a UUID string")
    return UUID(value)


def _payload_datetime(payload: dict[str, object], key: str) -> datetime | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"retention payload {key} must be an ISO datetime string")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


async def _tenant_ids(session: AsyncSession) -> list[UUID]:
    return list((await session.scalars(select(Tenant.id).order_by(Tenant.id))).all())


async def _enqueue_continuation(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    cursor_created_at: datetime | None,
    cursor_id: UUID | None,
) -> None:
    """Queue one continuation with an idempotency key for its cursor."""

    cursor_suffix = "start" if cursor_id is None else str(cursor_id)
    payload: dict[str, object] = {
        "tenant_id": str(tenant_id),
        "dry_run": False,
    }
    if cursor_created_at is not None:
        payload["cursor_created_at"] = cursor_created_at.isoformat()
    if cursor_id is not None:
        payload["cursor_id"] = str(cursor_id)
    await enqueue(
        session,
        "retention_sweep",
        payload,
        f"retention:{tenant_id}:{cursor_suffix}",
        tenant_id=tenant_id,
    )


async def _run_tenant(  # noqa: PLR0913 -- one bounded sweep needs these controls
    session: AsyncSession,
    tenant_id: UUID,
    *,
    now: datetime,
    dry_run: bool,
    storage: Storage | None,
    cursor_created_at: datetime | None = None,
    cursor_id: UUID | None = None,
    budget: int = _BATCH_SIZE,
) -> tuple[int, bool]:
    """Run one bounded tenant batch and report whether it queued a continuation."""

    settings = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    if settings is None:
        return 0, False

    if dry_run:
        candidates = await select_expired(
            session,
            settings,
            now,
            after_created_at=cursor_created_at,
            after_id=cursor_id,
        )
        get_logger().info(
            "retention_dry_run",
            tenant_id=str(tenant_id),
            candidate_count=len(candidates),
            candidate_ids=[str(document.id) for document in candidates],
        )
        return 0, False

    candidates = await select_expired(
        session,
        settings,
        now,
        after_created_at=cursor_created_at,
        after_id=cursor_id,
        limit=budget + 1,
    )
    batch = candidates[:budget]
    result = await purge(session, batch, storage=storage, now=now)
    get_logger().info(
        "retention_sweep_complete",
        tenant_id=str(tenant_id),
        candidate_count=len(batch),
        purged_count=len(result.purged_ids),
        blocked_count=len(result.blocked_ids),
    )
    if len(candidates) <= budget:
        return len(batch), False

    last = batch[-1]
    await _enqueue_continuation(
        session,
        tenant_id,
        cursor_created_at=last.created_at,
        cursor_id=last.id,
    )
    return len(batch), True


async def _run_in_tenant_context(  # noqa: PLR0913 -- mirrors bounded tenant sweep controls
    session: AsyncSession,
    tenant_id: UUID,
    *,
    now: datetime,
    dry_run: bool,
    storage: Storage | None,
    cursor_created_at: datetime | None = None,
    cursor_id: UUID | None = None,
    budget: int = _BATCH_SIZE,
) -> tuple[int, bool]:
    """Run a tenant batch whether the worker already opened tenant context or not."""

    if current_tenant_id.get() == tenant_id:
        return await _run_tenant(
            session,
            tenant_id,
            now=now,
            dry_run=dry_run,
            storage=storage,
            cursor_created_at=cursor_created_at,
            cursor_id=cursor_id,
            budget=budget,
        )
    async with with_tenant(session, tenant_id):
        return await _run_tenant(
            session,
            tenant_id,
            now=now,
            dry_run=dry_run,
            storage=storage,
            cursor_created_at=cursor_created_at,
            cursor_id=cursor_id,
            budget=budget,
        )


@job("retention_sweep")
async def retention_sweep(session: AsyncSession, payload: dict[str, object]) -> None:
    """Delete one bounded batch of expired raw objects per job invocation."""

    dry_run = payload.get("dry_run", False) is True
    now = datetime.now(UTC)
    requested_tenant = _payload_uuid(payload, "tenant_id")
    cursor_created_at = _payload_datetime(payload, "cursor_created_at")
    cursor_id = _payload_uuid(payload, "cursor_id")
    storage = None if dry_run else get_storage(get_settings())

    if requested_tenant is not None:
        await _run_in_tenant_context(
            session,
            requested_tenant,
            now=now,
            dry_run=dry_run,
            storage=storage,
            cursor_created_at=cursor_created_at,
            cursor_id=cursor_id,
        )
        return

    tenant_ids = await _tenant_ids(session)
    # That read opened a transaction; each tenant batch below opens its own in
    # with_tenant, which cannot begin inside it.
    await session.commit()
    remaining = _BATCH_SIZE
    for tenant_id in tenant_ids:
        if remaining == 0:
            await _enqueue_continuation(
                session,
                tenant_id,
                cursor_created_at=None,
                cursor_id=None,
            )
            return
        consumed, continued = await _run_in_tenant_context(
            session,
            tenant_id,
            now=now,
            dry_run=dry_run,
            storage=storage,
            budget=remaining,
        )
        if continued or dry_run:
            if continued:
                return
            continue
        remaining -= consumed


__all__ = ["retention_sweep"]
