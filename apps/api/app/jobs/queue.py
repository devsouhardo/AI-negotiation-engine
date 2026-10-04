"""Transactional primitives for the Postgres-backed job queue."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import ARRAY, Text, any_, bindparam, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.logging import job_id_var, tenant_id_var
from app.models.job import Job
from app.services.audit import audit

_MAX_ERROR_LENGTH = 4_096
_MAX_ATTEMPTS = 5
_TENANT_SETTING = text("SELECT set_config('app.tenant_id', :tenant_id, true)")
# A buyer waits on an import; the document pipeline backlog can wait for it (issue #567).
IMPORT_TABULAR_PRIORITY = 10


async def enqueue(  # noqa: PLR0913, PLR0917 -- public queue contract
    session: AsyncSession,
    name: str,
    payload: dict[str, object],
    idempotency_key: str,
    tenant_id: UUID | None = None,
    run_at: datetime | None = None,
    priority: int = 0,
) -> Job | None:
    """Insert one queued job, returning ``None`` when its key already exists."""

    values: dict[str, object] = {
        "id": Job.new(
            name=name,
            payload=payload,
            idempotency_key=idempotency_key,
            tenant_id=tenant_id,
            run_at=run_at,
        ).id,
        "name": name,
        "payload": payload,
        "idempotency_key": idempotency_key,
        "tenant_id": tenant_id,
        "priority": priority,
    }
    if run_at is not None:
        values["run_at"] = run_at

    statement = (
        insert(Job)
        .values(values)
        .on_conflict_do_nothing(index_elements=[Job.idempotency_key])
        .returning(Job)
    )
    result = await session.execute(statement)
    return result.scalar_one_or_none()


async def rerun_key(session: AsyncSession, base_key: str) -> str:
    """Idempotency key for work that must rerun whenever its inputs change.

    It dedupes only against a job with this key still queued, which will read the
    new inputs when it runs. Once one has started or finished it read the old
    inputs, so the next request gets its own key (``base_key:1``, ``:2``, ...).
    """

    started = await session.scalar(
        select(func.count())
        .select_from(Job)
        .where(Job.idempotency_key.startswith(base_key), Job.status != "queued")
    )
    return f"{base_key}:{started}" if started else base_key


async def dequeue(
    session: AsyncSession,
    worker_id: str,
    names: Sequence[str],
) -> Job | None:
    """Claim the highest-priority, earliest due matching job without waiting on another worker."""

    names_parameter = bindparam("job_names", type_=ARRAY(Text))
    candidate = (
        select(Job.id)
        .where(
            or_(
                Job.status == "queued",
                (Job.status == "running")
                & (Job.locked_at < func.now() - text("INTERVAL '15 minutes'")),
            ),
            Job.run_at <= func.now(),
            Job.name == any_(names_parameter),
        )
        .order_by(Job.priority.desc(), Job.run_at, Job.id)
        .with_for_update(skip_locked=True)
        .limit(1)
        .scalar_subquery()
    )
    statement = (
        update(Job)
        .where(Job.id == candidate)
        .values(
            status="running",
            locked_at=func.now(),
            locked_by=worker_id,
            attempts=Job.attempts + 1,
        )
        .returning(Job)
    )
    result = await session.execute(statement, {"job_names": list(names)})
    job = result.scalar_one_or_none()
    if job is not None:
        await session.refresh(job)
    return job


async def complete(session: AsyncSession, job: Job) -> None:
    """Mark a claimed job done and release its worker lock."""

    job.status = "done"
    job.locked_at = None
    job.locked_by = None
    await session.flush()


async def _audit_failure(session: AsyncSession, job: Job, action: str, attempts: int) -> None:
    """Write a failure audit row while preserving any caller tenant context.

    A global job (no ``job.tenant_id`` and no ambient tenant context either)
    writes a ``tenant_id=NULL`` row instead: no ``app.tenant_id`` session
    variable is set for that insert, matching the RLS policy branch that
    permits a NULL-tenant row only when no tenant context is open.
    """

    audit_tenant = job.tenant_id or current_tenant_id.get()
    if audit_tenant is None:
        tenant_value = tenant_id_var.get()
        audit_tenant = None if tenant_value is None else UUID(tenant_value)

    job_token = job_id_var.set(str(job.id))
    try:
        if audit_tenant is None:
            # The statement guard (app.db.guard.assert_tenant_context) still
            # requires a non-empty tenant context to permit touching a
            # tenant-scoped table. Satisfy it with the job's own id, which
            # carries no RLS meaning: global_row=True never reads it, and no
            # app.tenant_id session variable is ever set on the connection,
            # which is what lets the audit_log RLS policy accept a NULL
            # tenant_id.
            guard_token = current_tenant_id.set(job.id)
            try:
                await audit(
                    session,
                    action=action,
                    entity_type="job",
                    entity_id=job.id,
                    before={"status": "running", "attempts": attempts},
                    after={"status": job.status, "attempts": job.attempts},
                    global_row=True,
                )
                await session.flush()
            finally:
                current_tenant_id.reset(guard_token)
            return

        open_tenant = current_tenant_id.get()
        if open_tenant is not None and open_tenant != audit_tenant:
            raise RuntimeError("job audit tenant does not match the open tenant context")

        tenant_token = tenant_id_var.set(str(audit_tenant))
        context_token = current_tenant_id.set(audit_tenant)
        try:
            if open_tenant is None:
                await session.execute(_TENANT_SETTING, {"tenant_id": str(audit_tenant)})
            await audit(
                session,
                action=action,
                entity_type="job",
                entity_id=job.id,
                before={"status": "running", "attempts": attempts},
                after={"status": job.status, "attempts": job.attempts},
            )
            await session.flush()
        finally:
            current_tenant_id.reset(context_token)
            tenant_id_var.reset(tenant_token)
    finally:
        job_id_var.reset(job_token)


async def fail(session: AsyncSession, job: Job, error: str, *, permanent: bool = False) -> None:
    """Retry a failed job with fixed exponential backoff, or dead-letter it.

    ``permanent=True`` skips the retry: a condition like a missing job handler
    will never resolve itself by waiting, so retrying it only delays the
    dead-letter and the audit trail that comes with it.
    """

    attempts = job.attempts
    values: dict[str, object] = {
        "last_error": error[:_MAX_ERROR_LENGTH],
        "locked_at": None,
        "locked_by": None,
    }
    if not permanent and attempts < _MAX_ATTEMPTS:
        values["status"] = "queued"
        values["run_at"] = func.now() + text("make_interval(mins => :backoff_minutes)")
        action = "job.failed"
    else:
        values["status"] = "dead"
        action = "job.dead"

    statement = update(Job).where(Job.id == job.id).values(values)
    parameters = {"backoff_minutes": 2**attempts}
    await session.execute(statement, parameters)
    await session.refresh(job)
    await _audit_failure(session, job, action, attempts)


__all__ = ["IMPORT_TABULAR_PRIORITY", "complete", "dequeue", "enqueue", "fail"]
