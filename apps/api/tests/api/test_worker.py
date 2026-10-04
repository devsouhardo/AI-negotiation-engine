"""Prove the worker dispatches jobs, opens tenant context, and drains on shutdown."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
import sentry_sdk
from app.db.engine import get_engine
from app.integrations.resend import ResendError
from app.jobs.queue import dequeue, enqueue
from app.jobs.registry import _handlers, job
from app.jobs.worker import Worker
from app.logging import clear_context
from app.models.audit import AuditLog
from app.models.job import Job
from app.models.tenant import Tenant
from app.models.worker_heartbeat import WorkerHeartbeat
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from structlog.testing import capture_logs


@pytest.fixture(autouse=True)
def _isolated_registry() -> Iterator[None]:
    """Each test registers its own handlers; never leak them across tests."""

    saved = dict(_handlers)
    _handlers.clear()
    try:
        yield
    finally:
        _handlers.clear()
        _handlers.update(saved)


@pytest.fixture(autouse=True)
async def _fresh_worker_engine() -> AsyncIterator[None]:
    """``Worker`` uses the process-wide cached ``get_engine()``.

    pytest-asyncio gives each test its own event loop, but that cache
    persists across tests, so a pooled connection opened under one test's
    loop would get reused (and ping-checked) under a later test's different
    loop. Force a fresh engine, bound to this test's loop, each time.
    """

    get_engine.cache_clear()
    try:
        yield
    finally:
        await get_engine().dispose()
        get_engine.cache_clear()


@pytest.fixture
async def committed_session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session on its own connection whose writes are really committed.

    ``Worker`` opens its own sessions against the shared engine, so setup data
    for loop-driven tests must be visible across connections, unlike the
    savepoint-scoped ``db`` fixture.
    """

    async with AsyncSession(bind=engine, expire_on_commit=False) as session:
        yield session


async def test_runs_registered_handler_and_completes(db: AsyncSession) -> None:
    calls: list[dict[str, object]] = []

    @job("test.simple")
    async def _handler(session: AsyncSession, payload: dict[str, object]) -> None:
        del session
        calls.append(payload)

    enqueued = await enqueue(db, "test.simple", {"x": 1}, f"simple:{uuid4()}")
    assert enqueued is not None
    claimed = await dequeue(db, "worker-simple", ["test.simple"])
    assert claimed is enqueued

    await Worker().process_job(db, claimed)

    assert calls == [{"x": 1}]
    assert claimed.status == "done"
    assert claimed.locked_at is None
    assert claimed.locked_by is None


async def test_handler_exception_marks_failed_with_backoff(db: AsyncSession) -> None:
    @job("test.boom")
    async def _handler(session: AsyncSession, payload: dict[str, object]) -> None:
        del session, payload
        raise ValueError("boom")

    enqueued = await enqueue(db, "test.boom", {}, f"boom:{uuid4()}")
    assert enqueued is not None
    claimed = await dequeue(db, "worker-boom", ["test.boom"])
    assert claimed is not None

    await Worker().process_job(db, claimed)

    assert claimed.status == "queued"
    assert claimed.attempts == 1
    assert claimed.last_error is not None
    assert "boom" in claimed.last_error
    assert claimed.run_at > datetime.now(UTC)


async def test_non_retryable_error_dead_letters_at_once(db: AsyncSession) -> None:
    """#564: an error that says it is not retryable (a bad Resend key) skips the backoff."""

    @job("test.badkey")
    async def _handler(session: AsyncSession, payload: dict[str, object]) -> None:
        del session, payload
        raise ResendError("Resend returned 401", status=401)

    enqueued = await enqueue(db, "test.badkey", {}, f"badkey:{uuid4()}")
    assert enqueued is not None
    claimed = await dequeue(db, "worker-badkey", ["test.badkey"])
    assert claimed is not None

    await Worker().process_job(db, claimed)

    assert claimed.status == "dead"
    assert claimed.attempts == 1


async def test_tenant_handler_failure_after_db_touch_preserves_error_metadata(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = Tenant.new(name="Worker Failure Tenant", auth_org_id=f"org-worker-{uuid4()}")
    db.add(tenant)
    await db.flush()

    name = f"test.tenant-failure.{uuid4()}"
    captured_exceptions: list[BaseException] = []
    captured_scope: dict[str, object] = {}

    class _Scope:
        fingerprint: list[str] | None = None

        def set_tag(self, key: str, value: str) -> None:
            captured_scope[key] = value

    @contextlib.contextmanager
    def fake_scope() -> Iterator[_Scope]:
        scope = _Scope()
        yield scope
        captured_scope["fingerprint"] = scope.fingerprint

    monkeypatch.setattr(sentry_sdk, "new_scope", fake_scope)
    monkeypatch.setattr(sentry_sdk, "capture_exception", captured_exceptions.append)

    @job(name)
    async def _handler(session: AsyncSession, payload: dict[str, object]) -> None:
        del payload
        await session.execute(text("SELECT 1"))
        raise ValueError("tenant handler boom")

    enqueued = await enqueue(db, name, {}, f"tenant-failure:{uuid4()}", tenant_id=tenant.id)
    assert enqueued is not None
    claimed = await dequeue(db, "worker-tenant-failure", [name])
    assert claimed is not None
    await db.commit()

    with capture_logs() as events:
        await Worker().process_job(db, claimed)

    assert claimed.status == "queued"
    assert claimed.last_error is not None
    assert "ValueError: tenant handler boom" in claimed.last_error
    assert "MissingGreenlet" not in claimed.last_error
    assert len(captured_exceptions) == 1
    assert isinstance(captured_exceptions[0], ValueError)
    assert str(captured_exceptions[0]) == "tenant handler boom"
    failure_logs = [event for event in events if event.get("event") == "job handler failed"]
    assert failure_logs
    assert failure_logs[-1]["job_name"] == name
    assert failure_logs[-1]["job_id"] == str(claimed.id)
    assert captured_scope == {
        "job.name": name,
        "job.id": str(claimed.id),
        "fingerprint": ["job-failure", name],
    }


async def test_tenant_context_opened_for_tenant_job(db: AsyncSession) -> None:
    tenant = Tenant.new(name="Worker Tenant", auth_org_id=f"org-worker-{uuid4()}")
    db.add(tenant)
    await db.flush()

    seen: dict[str, str | None] = {}

    @job("test.tenant")
    async def _handler(session: AsyncSession, payload: dict[str, object]) -> None:
        del payload
        seen["tenant_id"] = await session.scalar(
            text("SELECT current_setting('app.tenant_id', true)")
        )

    enqueued = await enqueue(db, "test.tenant", {}, f"tenant:{uuid4()}", tenant_id=tenant.id)
    assert enqueued is not None
    claimed = await dequeue(db, "worker-tenant", ["test.tenant"])
    assert claimed is not None
    await db.commit()

    await Worker().process_job(db, claimed)

    assert seen["tenant_id"] == str(tenant.id)
    assert claimed.status == "done"


async def test_unknown_job_name_dead_letters_through_fail(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unknown-handler branch goes through queue.fail(permanent=True), dead on the first try."""

    # A prior test's with_tenant() block may have left tenant_id_var (logging
    # context) set; _audit_failure treats that as ambient tenant context.
    clear_context()
    enqueued = await enqueue(db, "test.missing", {}, f"missing:{uuid4()}")
    assert enqueued is not None
    claimed = await dequeue(db, "worker-missing", ["test.missing"])
    assert claimed is not None
    assert claimed.attempts == 1

    await Worker().process_job(db, claimed)

    assert claimed.status == "dead"
    assert claimed.last_error == "no handler registered"

    monkeypatch.setenv("ALLOW_UNSCOPED", "1")
    audit_row = await db.scalar(
        select(AuditLog).where(
            AuditLog.entity_type == "job",
            AuditLog.entity_id == claimed.id,
            AuditLog.action == "job.dead",
        )
    )
    assert audit_row is not None
    assert audit_row.tenant_id is None


async def test_shutdown_drains_running_job_then_exits(
    committed_session: AsyncSession, engine: AsyncEngine
) -> None:
    name = f"test.drain.{uuid4()}"
    started = asyncio.Event()

    @job(name)
    async def _handler(session: AsyncSession, payload: dict[str, object]) -> None:
        del session, payload
        started.set()
        await asyncio.sleep(2)

    enqueued = await enqueue(committed_session, name, {}, f"drain-key:{uuid4()}")
    assert enqueued is not None
    await committed_session.commit()
    job_id = enqueued.id

    worker = Worker(concurrency=1, poll_interval=0.05, shutdown_timeout=5)
    run_task = asyncio.create_task(worker.run())
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        await worker.shutdown()
        await asyncio.wait_for(run_task, timeout=1)

        async with AsyncSession(bind=engine, expire_on_commit=False) as check:
            row = await check.get(Job, job_id)
            assert row is not None
            assert row.status == "done"
    finally:
        if not run_task.done():
            run_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await run_task
        async with AsyncSession(bind=engine, expire_on_commit=False) as cleanup:
            await cleanup.execute(delete(Job).where(Job.id == job_id))
            await cleanup.commit()


async def test_shutdown_timeout_requeues_job(
    committed_session: AsyncSession, engine: AsyncEngine
) -> None:
    name = f"test.stuck.{uuid4()}"
    started = asyncio.Event()

    @job(name)
    async def _handler(session: AsyncSession, payload: dict[str, object]) -> None:
        del session, payload
        started.set()
        await asyncio.sleep(60)

    # A real tenant_id (job.tenant_id has no foreign key, so this need not
    # reference an actual Tenant row) keeps this test's audit_failure write
    # tenant-scoped rather than the global (NULL tenant_id) path: audit_log
    # is append-only, so a real committed global row here would permanently
    # block a later ALTER COLUMN ... SET NOT NULL migration downgrade in a
    # long-lived local database.
    enqueued = await enqueue(committed_session, name, {}, f"stuck-key:{uuid4()}", tenant_id=uuid4())
    assert enqueued is not None
    await committed_session.commit()
    job_id = enqueued.id

    worker = Worker(concurrency=1, poll_interval=0.05, shutdown_timeout=0.2)
    run_task = asyncio.create_task(worker.run())
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        await worker.shutdown()
        await asyncio.wait_for(run_task, timeout=1)

        async with AsyncSession(bind=engine, expire_on_commit=False) as check:
            row = await check.get(Job, job_id)
            assert row is not None
            assert row.status == "queued"
            assert row.last_error == "shutdown"
    finally:
        if not run_task.done():
            run_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await run_task
        async with AsyncSession(bind=engine, expire_on_commit=False) as cleanup:
            await cleanup.execute(delete(Job).where(Job.id == job_id))
            await cleanup.commit()


async def test_heartbeat_row_written(engine: AsyncEngine) -> None:
    worker = Worker(
        worker_id=f"test-heartbeat-{uuid4()}", poll_interval=0.05, heartbeat_interval=0.05
    )
    run_task = asyncio.create_task(worker.run())
    row: WorkerHeartbeat | None = None
    try:
        async with AsyncSession(bind=engine, expire_on_commit=False) as check:
            for _ in range(20):
                row = await check.scalar(
                    select(WorkerHeartbeat).where(WorkerHeartbeat.worker_id == worker.worker_id)
                )
                if row is not None:
                    break
                await asyncio.sleep(0.05)
        assert row is not None
        assert row.last_seen_at is not None
    finally:
        await worker.shutdown()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(run_task, timeout=6)
        if not run_task.done():
            run_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await run_task
        async with AsyncSession(bind=engine, expire_on_commit=False) as cleanup:
            await cleanup.execute(
                delete(WorkerHeartbeat).where(WorkerHeartbeat.worker_id == worker.worker_id)
            )
            await cleanup.commit()


COVERS: list[str] = []
