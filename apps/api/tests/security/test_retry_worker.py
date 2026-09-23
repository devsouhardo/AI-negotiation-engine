"""Fault-injection proof that permanent worker failures reach the dead queue."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
import sentry_sdk
from app.db.tenant import with_tenant
from app.jobs.queue import dequeue, enqueue
from app.jobs.registry import _handlers, job
from app.jobs.worker import Worker
from app.models.audit import AuditLog
from app.models.job import Job
from app.models.tenant import Tenant
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tests.security.faults import count


class _MemoryTransport(Transport):
    """Sentry SDK transport that stores captured event envelopes in memory."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[object] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        for item in envelope.items:
            captured = item.get_event()
            if captured is not None:
                self.events.append(captured)


@pytest.fixture(autouse=True)
def _isolated_registry() -> Iterator[None]:
    saved = dict(_handlers)
    _handlers.clear()
    try:
        yield
    finally:
        _handlers.clear()
        _handlers.update(saved)


@pytest.mark.gate
async def test_permanent_failure_reaches_dead_after_five(
    db: AsyncSession,
) -> None:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Retry worker {suffix}",
        auth_org_id=f"retry-worker-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    tenant_id = tenant.id
    await db.commit()

    name = f"test.retry_worker.{uuid4()}"

    @job(name)
    async def _handler(session: AsyncSession, payload: dict[str, object]) -> None:
        del session, payload
        raise RuntimeError("scripted permanent handler failure")

    enqueued = await enqueue(
        db,
        name,
        {},
        f"retry-worker:{uuid4()}",
        tenant_id=tenant_id,
    )
    assert enqueued is not None
    await db.commit()
    job_id = enqueued.id
    worker = Worker(worker_id="worker-retry-proof")
    transport = _MemoryTransport()
    sentry_client = sentry_sdk.Client(
        dsn="https://public@example.invalid/1",
        transport=transport,
        default_integrations=False,
        send_default_pii=False,
    )

    try:
        with sentry_sdk.new_scope() as scope:
            scope.set_client(sentry_client)
            for expected_attempt in range(1, 6):
                if expected_attempt > 1:
                    await db.execute(update(Job).where(Job.id == job_id).values(run_at=func.now()))
                    await db.commit()

                claimed = await dequeue(db, worker.worker_id, [name])
                assert claimed is not None
                assert claimed.attempts == expected_attempt
                await db.commit()
                await worker.process_job(db, claimed)

                if expected_attempt < 5:
                    assert claimed.status == "queued"
                else:
                    assert claimed.status == "dead"
                assert claimed.last_error is not None
                assert "scripted permanent handler failure" in claimed.last_error

            sentry_client.flush(timeout=2)
    finally:
        sentry_client.close()

    assert len(transport.events) == 5
    async with with_tenant(db, tenant_id) as scoped:
        stored = await scoped.scalar(select(Job).where(Job.id == job_id))
        assert stored is not None
        assert stored.status == "dead"
        assert stored.attempts == 5
        assert stored.last_error is not None
        assert await count(scoped, AuditLog, tenant_id=tenant_id, action="external_call") == 0
