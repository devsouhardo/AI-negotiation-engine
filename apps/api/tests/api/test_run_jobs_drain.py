"""``POST /testing/run-jobs`` waits for a job another worker holds, then drains again."""

import asyncio
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from app.config import Settings
from app.db.engine import _async_database_url
from app.models.job import Job
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool


@pytest.fixture
async def committed_engine(settings: Settings, engine: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    """A second engine so rows commit for real, visible to the endpoint's own sessions."""

    del engine  # migrations first
    committed = create_async_engine(
        _async_database_url(str(settings.DATABASE_URL_TEST)), poolclass=NullPool
    )
    try:
        yield committed
    finally:
        await committed.dispose()


async def test_run_jobs_waits_for_a_job_held_by_another_worker(
    client: httpx.AsyncClient, committed_engine: AsyncEngine
) -> None:
    job = Job.new(name="job_cleanup", payload={}, idempotency_key=f"drain-test:{time.time_ns()}")
    job.status = "running"
    job.locked_by = "ci-worker"
    job.locked_at = datetime.now(UTC)
    job_id = job.id
    async with AsyncSession(bind=committed_engine) as session:
        session.add(job)
        await session.commit()

    async def finish_later() -> None:
        await asyncio.sleep(0.6)
        async with AsyncSession(bind=committed_engine) as session:
            await session.execute(update(Job).where(Job.id == job_id).values(status="done"))
            await session.commit()

    try:
        started = time.monotonic()
        finisher = asyncio.create_task(finish_later())
        response = await client.post("/testing/run-jobs")
        await finisher
        assert response.status_code == 200, response.text
        assert response.json() == {"ran": 0}
        assert time.monotonic() - started >= 0.6
    finally:
        async with AsyncSession(bind=committed_engine) as session:
            await session.execute(delete(Job).where(Job.id == job_id))
            await session.commit()


COVERS = [
    "POST /testing/run-jobs",
]
