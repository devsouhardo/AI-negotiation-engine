"""Cron scheduler tests for idempotency, fan-out and schedule syncing."""

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from app.db.tenant import with_tenant
from app.jobs import cron as cron_module
from app.jobs.cron import sync_schedules, tick
from app.models.cron import Cron
from app.models.job import Job
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from freezegun import freeze_time
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


def _spec(name: str, schedule: str, tenant_fanout: bool = False) -> dict[str, object]:
    return {"name": name, "schedule": schedule, "tenant_fanout": tenant_fanout}


@pytest.fixture
def isolated_schedules(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    schedules = [_spec(f"test.cron.{uuid4().hex}", "* * * * *")]
    monkeypatch.setattr(cron_module, "CRON_SCHEDULES", schedules)
    return schedules


async def _jobs(db: AsyncSession, name: str) -> list[Job]:
    return list((await db.scalars(select(Job).where(Job.name == name).order_by(Job.id))).all())


@freeze_time("2026-09-14 16:30:30+00:00")
async def test_tick_enqueues_once_per_slot(
    db: AsyncSession, isolated_schedules: list[dict[str, object]]
) -> None:
    name = str(isolated_schedules[0]["name"])
    await sync_schedules(db)
    now = datetime.now(UTC)

    await tick(db, now)
    await tick(db, now)

    rows = await _jobs(db, name)
    assert len(rows) == 1
    assert rows[0].idempotency_key == f"cron:{name}:2026-09-14T16:30:00+00:00"


async def test_two_workers_ticking_concurrently_enqueue_once(
    db: AsyncSession,
    engine: AsyncEngine,
    isolated_schedules: list[dict[str, object]],
) -> None:
    name = str(isolated_schedules[0]["name"])
    async with AsyncSession(bind=engine, expire_on_commit=False) as setup:
        await sync_schedules(setup)
    now = datetime(2026, 9, 14, 16, 30, tzinfo=UTC)

    async with (
        AsyncSession(bind=engine, expire_on_commit=False) as first,
        AsyncSession(bind=engine, expire_on_commit=False) as second,
    ):
        await asyncio.gather(tick(first, now), tick(second, now))

    async with AsyncSession(bind=engine, expire_on_commit=False) as check:
        rows = await _jobs(check, name)
    assert len(rows) == 1


async def test_missed_slots_collapse_to_latest(
    db: AsyncSession, isolated_schedules: list[dict[str, object]]
) -> None:
    name = str(isolated_schedules[0]["name"])
    isolated_schedules[0]["schedule"] = "*/15 * * * *"
    await sync_schedules(db)

    await tick(db, datetime(2026, 9, 14, 10, 47, tzinfo=UTC))
    await tick(db, datetime(2026, 9, 14, 11, 47, tzinfo=UTC))

    rows = await _jobs(db, name)
    assert len(rows) == 2
    assert rows[-1].idempotency_key.endswith("2026-09-14T11:45:00+00:00")


async def test_tenant_fanout_creates_one_job_per_tenant_with_tenant_id(
    db: AsyncSession, isolated_schedules: list[dict[str, object]]
) -> None:
    name = str(isolated_schedules[0]["name"])
    isolated_schedules[0]["tenant_fanout"] = True
    tenants = [
        Tenant.new(name=f"Cron Tenant {uuid4()}", auth_org_id=f"cron-org-{uuid4()}")
        for _ in range(2)
    ]
    db.add_all(tenants)
    await db.flush()
    await db.commit()
    for tenant in tenants:
        async with with_tenant(db, tenant.id):
            db.add(TenantSettings.new(tenant.id))
    await sync_schedules(db)

    await tick(db, datetime(2026, 9, 14, 10, 1, tzinfo=UTC))

    rows = await _jobs(db, name)
    assert {row.tenant_id for row in rows} == {tenant.id for tenant in tenants}
    assert all(f":{row.tenant_id}" in row.idempotency_key for row in rows)


async def test_digest_slot_uses_tenant_timezone(
    db: AsyncSession, isolated_schedules: list[dict[str, object]]
) -> None:
    name = str(isolated_schedules[0]["name"])
    isolated_schedules[0].update({"schedule": "0 7 * * 1", "tenant_fanout": True})
    tenant = Tenant.new(name=f"Dhaka Cron Tenant {uuid4()}", auth_org_id=f"cron-org-{uuid4()}")
    db.add(tenant)
    await db.flush()
    await db.commit()
    async with with_tenant(db, tenant.id):
        settings = TenantSettings.new(tenant.id)
        settings.timezone = "Asia/Dhaka"
        db.add(settings)
    await sync_schedules(db)

    await tick(db, datetime(2026, 9, 14, 1, 5, tzinfo=UTC))

    rows = [row for row in await _jobs(db, name) if row.tenant_id == tenant.id]
    assert len(rows) == 1
    assert "2026-09-14T01:00:00+00:00" in rows[0].idempotency_key


async def test_sync_schedules_upserts_code_list(
    db: AsyncSession, isolated_schedules: list[dict[str, object]]
) -> None:
    name = str(isolated_schedules[0]["name"])
    isolated_schedules[0]["schedule"] = "0 1 * * *"
    await sync_schedules(db)
    isolated_schedules[0]["schedule"] = "0 2 * * *"
    await sync_schedules(db)

    row = await db.get(Cron, name)
    assert row is not None
    assert row.schedule == "0 2 * * *"
    assert row.tenant_fanout is False


COVERS: list[str] = []
