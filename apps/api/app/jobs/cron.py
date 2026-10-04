"""Code-owned cron schedules and the worker's recurring-job ticker."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TypedDict, cast
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter  # type: ignore[import-untyped]
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.tenant import with_tenant
from app.jobs.queue import enqueue
from app.jobs.sync_mailbox import SYNC_ALL_JOB, SYNC_SCHEDULE
from app.models.cron import Cron
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings


class CronSchedule(TypedDict):
    """One code-owned recurring job registration."""

    name: str
    schedule: str
    tenant_fanout: bool


CRON_SCHEDULES: list[CronSchedule] = [
    {"name": "retention_sweep", "schedule": "0 3 * * *", "tenant_fanout": False},
    {"name": "fx_refresh", "schedule": "30 16 * * *", "tenant_fanout": False},
    {"name": "weekly_digest", "schedule": "0 7 * * 1", "tenant_fanout": True},
    {"name": "scan_opportunities", "schedule": "0 2 * * *", "tenant_fanout": False},
    {"name": "realize_savings", "schedule": "0 1 * * *", "tenant_fanout": False},
    {"name": "supplier_score", "schedule": "0 4 * * *", "tenant_fanout": False},
    {"name": "contract_alerts", "schedule": "0 5 * * *", "tenant_fanout": False},
    {"name": "job_cleanup", "schedule": "0 6 * * *", "tenant_fanout": False},
    # A no-op unless NYLAS_ENABLED; see app/jobs/handlers.py.
    {"name": SYNC_ALL_JOB, "schedule": SYNC_SCHEDULE, "tenant_fanout": False},
]


def _normalise_datetime(value: datetime) -> datetime:
    """Return an aware UTC datetime for scheduler comparisons."""

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def latest_slot(schedule: str, now: datetime, timezone: ZoneInfo | None = None) -> datetime:
    """Compute the latest cron occurrence at or before ``now``.

    ``croniter.get_prev`` is exclusive when ``now`` is exactly on a schedule
    boundary, so a microsecond is added to make the boundary inclusive.
    """

    base = now if timezone is None else now.astimezone(timezone)
    slot = cast("datetime", croniter(schedule, base + timedelta(microseconds=1)).get_prev(datetime))
    if slot.tzinfo is None:
        slot = slot.replace(tzinfo=base.tzinfo or UTC)
    return slot.astimezone(UTC)


async def sync_schedules(session: AsyncSession) -> None:
    """Upsert the code-owned schedule list without changing recorded slots."""

    if session.in_transaction():
        await session.commit()
    async with session.begin():
        for spec in CRON_SCHEDULES:
            statement = (
                insert(Cron)
                .values(
                    name=spec["name"],
                    schedule=spec["schedule"],
                    tenant_fanout=spec["tenant_fanout"],
                )
                .on_conflict_do_update(
                    index_elements=[Cron.name],
                    set_={
                        "schedule": spec["schedule"],
                        "tenant_fanout": spec["tenant_fanout"],
                    },
                )
            )
            await session.execute(statement)


async def _tick_global(session: AsyncSession, spec: CronSchedule, now: datetime) -> None:
    """Evaluate one UTC schedule while holding its row lock."""

    async with session.begin():
        cron = await session.scalar(select(Cron).where(Cron.name == spec["name"]).with_for_update())
        if cron is None:
            return
        slot = latest_slot(spec["schedule"], now)
        if cron.last_slot is not None and _normalise_datetime(cron.last_slot) >= slot:
            return
        await enqueue(
            session,
            spec["name"],
            {},
            f"cron:{spec['name']}:{slot.isoformat()}",
        )
        cron.last_slot = slot
        await session.flush()


async def _active_tenant_ids(session: AsyncSession) -> list[UUID]:
    """Return all tenant ids; Tenant has no inactive/status column."""

    if session.in_transaction():
        await session.commit()
    result = await session.scalars(select(Tenant.id).order_by(Tenant.id))
    tenant_ids = list(result.all())
    await session.commit()
    return tenant_ids


def _tenant_timezone(value: str) -> ZoneInfo:
    """Resolve a persisted IANA timezone, falling back safely to UTC."""

    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


async def _tick_for_tenant(
    session: AsyncSession, spec: CronSchedule, tenant_id: UUID, now: datetime
) -> None:
    """Evaluate a tenant-fanout schedule inside that tenant's transaction."""

    async with with_tenant(session, tenant_id):
        cron = await session.scalar(select(Cron).where(Cron.name == spec["name"]).with_for_update())
        settings = await session.scalar(
            select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
        )
        if cron is None or settings is None or not settings.digest_enabled:
            return

        timezone = _tenant_timezone(settings.timezone)
        slot = latest_slot(spec["schedule"], now, timezone)
        await enqueue(
            session,
            spec["name"],
            {},
            f"cron:{spec['name']}:{slot.isoformat()}:{tenant_id}",
            tenant_id=tenant_id,
        )
        # Fan-out slots are tenant-local, so the single registry timestamp is
        # only an informational high-water mark. Idempotency keys prevent a
        # second tick from creating a duplicate for the same tenant and slot.
        if cron.last_slot is None or _normalise_datetime(cron.last_slot) < slot:
            cron.last_slot = slot
        await session.flush()


async def tick(session: AsyncSession, now: datetime) -> None:
    """Enqueue the latest due slot for every registered schedule."""

    current = _normalise_datetime(now)
    for spec in CRON_SCHEDULES:
        if not spec["tenant_fanout"]:
            await _tick_global(session, spec, current)

    fanout_specs = [spec for spec in CRON_SCHEDULES if spec["tenant_fanout"]]
    if not fanout_specs:
        return
    tenant_ids = await _active_tenant_ids(session)
    for spec in fanout_specs:
        for tenant_id in tenant_ids:
            await _tick_for_tenant(session, spec, tenant_id, current)


async def run_forever(stop_event: asyncio.Event) -> None:
    """Run schedule sync and ticks until the worker asks the loop to stop."""

    # Imported lazily to keep this module's scheduling functions easy to test
    # with a caller-provided session.
    from app.db.engine import get_engine  # noqa: PLC0415
    from app.db.session import SessionLocal  # noqa: PLC0415

    async with SessionLocal(bind=get_engine()) as session:
        await sync_schedules(session)
    while not stop_event.is_set():
        async with SessionLocal(bind=get_engine()) as session:
            await tick(session, datetime.now(UTC))
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=60.0)
        except TimeoutError:
            continue


__all__ = ["CRON_SCHEDULES", "latest_slot", "run_forever", "sync_schedules", "tick"]
