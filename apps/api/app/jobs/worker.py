"""The worker loop: claims queued jobs, dispatches them to registered handlers.

``Worker.run()`` polls for the registered job names, runs each claimed job in
its own task and its own session, renews the lock on long-running jobs, and
writes a liveness heartbeat. ``Worker.shutdown()`` stops new claims and drains
running work, failing anything that does not finish in time so it is retried.
"""

import asyncio
import contextlib
import random
import traceback
from socket import gethostname
from uuid import UUID, uuid4

import sentry_sdk
from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.db.engine import get_engine
from app.db.session import SessionLocal
from app.db.tenant import with_tenant
from app.jobs.queue import complete, dequeue, fail
from app.jobs.registry import handlers
from app.logging import bind_job, clear_context, get_logger
from app.models.job import Job
from app.models.worker_heartbeat import WorkerHeartbeat

_POLL_JITTER_FRACTION = 0.25


def _default_worker_id() -> str:
    return f"{gethostname()}:{uuid4().hex[:8]}"


class Worker:
    """Polls the job queue and dispatches claimed jobs to registered handlers."""

    def __init__(  # noqa: PLR0913 -- public worker configuration surface
        self,
        *,
        concurrency: int = 4,
        poll_interval: float = 1.0,
        worker_id: str | None = None,
        lock_renew_interval: float = 300.0,
        heartbeat_interval: float = 30.0,
        shutdown_timeout: float = 25.0,
    ) -> None:
        self.concurrency = concurrency
        self.poll_interval = poll_interval
        self.worker_id = worker_id if worker_id is not None else _default_worker_id()
        self.lock_renew_interval = lock_renew_interval
        self.heartbeat_interval = heartbeat_interval
        self.shutdown_timeout = shutdown_timeout
        self._stopping = asyncio.Event()
        self._running_jobs: dict[UUID, asyncio.Task[None]] = {}

    async def run(self) -> None:
        """Poll for registered job names until :meth:`shutdown` is called."""

        logger = get_logger()
        logger.info("worker started", worker_id=self.worker_id)
        self._stopping.clear()
        heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        renew_task = asyncio.create_task(self._lock_renew_loop())
        try:
            await self._poll_loop()
        finally:
            background = (heartbeat_task, renew_task)
            # Both loops check _stopping right after their interruptible sleep and
            # return on their own; wait for that instead of cancelling mid-write,
            # which would abandon an in-flight asyncpg connection.
            _, pending = await asyncio.wait(background, timeout=5)
            for task in pending:
                task.cancel()
            for task in background:
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        logger.info("worker stopped", worker_id=self.worker_id)

    async def shutdown(self) -> None:
        """Stop claiming new jobs and drain running ones within ``shutdown_timeout``."""

        self._stopping.set()
        running = list(self._running_jobs.items())
        if not running:
            return
        _, pending = await asyncio.wait(
            [task for _, task in running], timeout=self.shutdown_timeout
        )
        for job_id, task in running:
            if task in pending:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                await self._requeue_after_timeout(job_id)

    async def _requeue_after_timeout(self, job_id: UUID) -> None:
        async with SessionLocal(bind=get_engine()) as session:
            job = await session.get(Job, job_id)
            if job is None or job.status != "running":
                return
            await fail(session, job, "shutdown")
            await session.commit()

    async def process_job(self, session: AsyncSession, job: Job) -> None:
        """Run one already-claimed job to completion, failure, or dead-letter."""

        # ``with_tenant`` rolls back its transaction when a handler raises. A
        # rollback expires ORM attributes, so capture everything needed by the
        # failure path before entering that boundary.
        job_id = job.id
        job_name = job.name
        job_tenant_id = job.tenant_id
        job_payload = dict(job.payload)
        job_attempts = job.attempts
        bind_job(str(job_id))
        logger = get_logger()
        try:
            handler = handlers().get(job_name)
            if handler is None:
                logger.error("no handler registered for job", job_name=job_name)
                await fail(session, job, "no handler registered", permanent=True)
                await session.commit()
                if job.status == "dead":
                    await self._record_dead_pipeline_stage(
                        session,
                        job_name,
                        job_payload,
                        job_tenant_id,
                        "no handler registered",
                    )
                return
            try:
                if job_tenant_id is not None:
                    async with with_tenant(session, job_tenant_id):
                        await handler(session, job.payload)
                else:
                    await handler(session, job.payload)
            except Exception as exc:
                error = traceback.format_exc()
                logger.error(
                    "job handler failed",
                    job_name=job_name,
                    job_id=str(job_id),
                    error=str(exc),
                )
                with sentry_sdk.new_scope() as scope:
                    scope.set_tag("job.name", job_name)
                    scope.set_tag("job.id", str(job_id))
                    # Group every failure of this handler into one Sentry issue
                    # regardless of the exception message or stack shape, so a
                    # flapping handler does not fan out into many issues.
                    scope.fingerprint = ["job-failure", job_name]
                    sentry_sdk.capture_exception(exc)
                # Restore the values that ``fail`` needs without triggering an
                # implicit refresh of the rollback-expired ORM instance.
                set_committed_value(job, "id", job_id)
                set_committed_value(job, "tenant_id", job_tenant_id)
                set_committed_value(job, "attempts", job_attempts)
                # An error that knows waiting will not fix it (a revoked API
                # key) dead-letters now instead of burning the backoff.
                await fail(session, job, error, permanent=getattr(exc, "retryable", True) is False)
                await session.commit()
                if job.status == "dead":
                    await self._record_dead_pipeline_stage(
                        session,
                        job_name,
                        job_payload,
                        job_tenant_id,
                        str(exc),
                    )
                return
            await complete(session, job)
            await session.commit()
        finally:
            clear_context()

    async def _record_dead_pipeline_stage(
        self,
        session: AsyncSession,
        job_name: str,
        payload: dict[str, object],
        tenant_id: UUID | None,
        error: str,
    ) -> None:
        """Route a dead document-stage job after its failure transaction commits."""
        if tenant_id is None:
            return
        from app.jobs.pipeline import record_dead_stage  # noqa: PLC0415

        try:
            async with with_tenant(session, tenant_id):
                await record_dead_stage(session, job_name, payload, error)
        except Exception:
            get_logger().exception(
                "dead pipeline stage review routing failed",
                job_name=job_name,
                tenant_id=str(tenant_id),
            )

    async def _poll_loop(self) -> None:
        names = list(handlers().keys())
        while not self._stopping.is_set():
            claimed_any = False
            if names:
                while len(self._running_jobs) < self.concurrency and not self._stopping.is_set():
                    claimed = await self._dequeue_one(names)
                    if claimed is None:
                        break
                    claimed_any = True
                    self._spawn(claimed.id)
            if not claimed_any:
                jitter = random.uniform(0, self.poll_interval * _POLL_JITTER_FRACTION)  # noqa: S311
                await self._interruptible_sleep(self.poll_interval + jitter)

    async def _dequeue_one(self, names: list[str]) -> Job | None:
        async with SessionLocal(bind=get_engine()) as session, session.begin():
            return await dequeue(session, self.worker_id, names)

    def _spawn(self, job_id: UUID) -> None:
        def _forget(_task: asyncio.Task[None]) -> None:
            self._running_jobs.pop(job_id, None)

        task = asyncio.create_task(self._run_claimed(job_id))
        self._running_jobs[job_id] = task
        task.add_done_callback(_forget)

    async def _run_claimed(self, job_id: UUID) -> None:
        async with SessionLocal(bind=get_engine()) as session:
            claimed = await session.get(Job, job_id)
            if claimed is None:
                return
            # Close the transaction session.get() autobegan: with_tenant() needs
            # a transaction-free session so it can open its own.
            await session.commit()
            await self.process_job(session, claimed)

    async def _heartbeat_loop(self) -> None:
        while True:
            try:
                await self._write_heartbeat()
            except Exception:
                get_logger().exception("heartbeat write failed", worker_id=self.worker_id)
            await self._interruptible_sleep(self.heartbeat_interval)
            if self._stopping.is_set():
                return

    async def _write_heartbeat(self) -> None:
        async with SessionLocal(bind=get_engine()) as session, session.begin():
            statement = (
                insert(WorkerHeartbeat)
                .values(
                    worker_id=self.worker_id,
                    last_seen_at=func.now(),
                    running_jobs=len(self._running_jobs),
                )
                .on_conflict_do_update(
                    index_elements=[WorkerHeartbeat.worker_id],
                    set_={
                        "last_seen_at": func.now(),
                        "running_jobs": len(self._running_jobs),
                    },
                )
            )
            await session.execute(statement)

    async def _lock_renew_loop(self) -> None:
        while True:
            await self._interruptible_sleep(self.lock_renew_interval)
            if self._stopping.is_set():
                return
            if self._running_jobs:
                async with SessionLocal(bind=get_engine()) as session, session.begin():
                    await session.execute(
                        update(Job)
                        .where(Job.id.in_(self._running_jobs.keys()))
                        .values(locked_at=func.now())
                    )

    async def _interruptible_sleep(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stopping.wait(), timeout=seconds)


__all__ = ["Worker"]
