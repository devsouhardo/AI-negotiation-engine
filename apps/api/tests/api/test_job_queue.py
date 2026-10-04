"""Prove the Postgres-backed queue's idempotency, locking and retry rules."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from app.jobs.queue import IMPORT_TABULAR_PRIORITY, dequeue, enqueue, fail
from app.logging import clear_context
from app.models.audit import AuditLog
from app.models.job import Job
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


async def test_enqueue_duplicate_key_returns_none_and_single_row(
    db: AsyncSession,
) -> None:
    key = f"test-duplicate:{uuid4()}"
    first = await enqueue(
        db,
        "test.duplicate",
        {"document_id": str(uuid4())},
        key,
    )
    second = await enqueue(
        db,
        "test.duplicate",
        {"document_id": str(uuid4())},
        key,
    )

    assert first is not None
    assert second is None
    rows = (await db.scalars(select(Job).where(Job.idempotency_key == key))).all()
    assert len(rows) == 1


async def test_dequeue_respects_run_at_and_name_filter(db: AsyncSession) -> None:
    now = datetime.now(UTC)
    await enqueue(
        db,
        "test.future",
        {"document_id": str(uuid4())},
        f"future:{uuid4()}",
        run_at=now + timedelta(minutes=5),
    )
    await enqueue(
        db,
        "test.other",
        {"document_id": str(uuid4())},
        f"other:{uuid4()}",
        run_at=now - timedelta(minutes=1),
    )
    ready = await enqueue(
        db,
        "test.ready",
        {"document_id": str(uuid4())},
        f"ready:{uuid4()}",
        run_at=now - timedelta(minutes=1),
    )
    assert ready is not None

    assert await dequeue(db, "worker-filter", ["test.ready"]) is ready
    assert await dequeue(db, "worker-filter", ["test.ready"]) is None


async def test_import_tabular_claimed_before_earlier_pipeline_backlog(db: AsyncSession) -> None:
    """A buyer's import enqueued after a pipeline backlog is claimed first (issue #567)."""

    earlier = datetime.now(UTC) - timedelta(minutes=10)
    for _ in range(5):
        await enqueue(
            db,
            "parse_document",
            {"document_id": str(uuid4())},
            f"backlog:{uuid4()}",
            run_at=earlier,
        )
    imported = await enqueue(
        db,
        "import_tabular",
        {"import_run_id": str(uuid4())},
        f"import:{uuid4()}",
        priority=IMPORT_TABULAR_PRIORITY,
    )
    assert imported is not None

    claimed = await dequeue(db, "worker-priority", ["parse_document", "import_tabular"])

    assert claimed is imported


async def test_two_workers_never_get_same_job(engine: AsyncEngine) -> None:
    name = f"test.concurrent:{uuid4()}"
    jobs: list[Job] = []
    async with AsyncSession(bind=engine, expire_on_commit=False) as seed:
        for _ in range(20):
            job = await enqueue(
                seed,
                name,
                {"document_id": str(uuid4())},
                f"concurrent:{uuid4()}",
            )
            assert job is not None
            jobs.append(job)
        await seed.commit()

    async def take(worker_id: str) -> list[object]:
        claimed: list[object] = []
        async with AsyncSession(bind=engine, expire_on_commit=False) as session:
            for _ in range(10):
                job = await dequeue(session, worker_id, [name])
                assert job is not None
                claimed.append(job.id)
                await session.commit()
        return claimed

    first, second = await asyncio.gather(take("worker-a"), take("worker-b"))
    try:
        assert len(set(first).intersection(second)) == 0
        assert set(first) | set(second) == {job.id for job in jobs}
    finally:
        async with AsyncSession(bind=engine, expire_on_commit=False) as cleanup:
            await cleanup.execute(delete(Job).where(Job.id.in_([job.id for job in jobs])))
            await cleanup.commit()


async def test_fail_backoff_schedule(db: AsyncSession) -> None:
    job = await enqueue(
        db,
        "test.retry",
        {"document_id": str(uuid4())},
        f"retry:{uuid4()}",
        tenant_id=uuid4(),
    )
    assert job is not None

    for attempt, minutes in enumerate((2, 4, 8, 16), start=1):
        claimed = await dequeue(db, "worker-retry", ["test.retry"])
        assert claimed is job
        before = datetime.now(UTC)
        await fail(db, job, f"failure {attempt}")
        assert job.status == "queued"
        assert job.attempts == attempt
        assert job.run_at is not None
        assert timedelta(minutes=minutes - 0.1) < job.run_at - before
        assert job.run_at - before < timedelta(minutes=minutes + 0.1)
        job.run_at = datetime.now(UTC) - timedelta(seconds=1)
        await db.flush()

    claimed = await dequeue(db, "worker-retry", ["test.retry"])
    assert claimed is job
    await fail(db, job, "fifth failure")
    assert job.status == "dead"
    assert job.attempts == 5


async def test_stale_running_job_reclaimed(db: AsyncSession) -> None:
    job = await enqueue(
        db,
        "test.stale",
        {"document_id": str(uuid4())},
        f"stale:{uuid4()}",
    )
    assert job is not None
    job.status = "running"
    job.attempts = 1
    job.locked_at = datetime.now(UTC) - timedelta(minutes=16)
    job.locked_by = "crashed-worker"
    await db.flush()

    reclaimed = await dequeue(db, "replacement-worker", ["test.stale"])

    assert reclaimed is job
    assert job.status == "running"
    assert job.attempts == 2
    assert job.locked_by == "replacement-worker"


async def test_error_truncated_to_4kb(db: AsyncSession) -> None:
    job = await enqueue(
        db,
        "test.error",
        {"document_id": str(uuid4())},
        f"error:{uuid4()}",
        tenant_id=uuid4(),
    )
    assert job is not None
    assert await dequeue(db, "worker-error", ["test.error"]) is job

    error = "x" * 5000
    await fail(db, job, error)

    assert job.last_error == error[:4096]
    assert len(job.last_error or "") == 4096


async def test_fail_writes_global_audit_row_for_tenantless_job(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A global job (no tenant, no ambient tenant context) still gets audited."""

    # A prior test's with_tenant() block may have left tenant_id_var (logging
    # context) set; _audit_failure treats that as ambient tenant context.
    clear_context()
    job = await enqueue(
        db,
        "test.global-failure",
        {"document_id": str(uuid4())},
        f"global-failure:{uuid4()}",
    )
    assert job is not None
    claimed = await dequeue(db, "worker-global", ["test.global-failure"])
    assert claimed is job

    await fail(db, job, "no tenant to scope this to")

    monkeypatch.setenv("ALLOW_UNSCOPED", "1")
    row = await db.scalar(
        select(AuditLog).where(
            AuditLog.entity_type == "job",
            AuditLog.entity_id == job.id,
        )
    )
    assert row is not None
    assert row.tenant_id is None
    assert row.action in ("job.failed", "job.dead")


def test_rls_exempt_entry_present_with_reason() -> None:
    exemptions = Path(__file__).parents[2] / "app" / "db" / "rls_exempt.txt"
    lines = [line.split(maxsplit=1) for line in exemptions.read_text().splitlines()]
    assert [fields for fields in lines if fields and fields[0] == "job"] == [
        ["job", "worker dequeues across tenants; handlers open with_tenant themselves"]
    ]


COVERS: list[str] = []
