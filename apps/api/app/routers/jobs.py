"""Administrative job and cron observability endpoints."""

import hashlib
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require
from app.auth.permissions import Permission
from app.auth.principal import Principal
from app.db.guard import current_tenant_id
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.errors import Conflict, Forbidden, NotFound
from app.models.cron import Cron
from app.models.job import Job
from app.services.audit import audit

router = APIRouter(tags=["jobs"])

_LIST_LIMIT = 200
_REDACTED_KEY_PARTS = ("token", "secret", "url")
_RETRYABLE_STATUSES = {"dead", "failed"}


class CronRead(BaseModel):
    """Public representation of a code-owned schedule."""

    model_config = ConfigDict(from_attributes=True)

    name: str
    schedule: str
    tenant_fanout: bool
    last_slot: datetime | None


class JobRead(BaseModel):
    """Admin-facing job row with its payload redacted for display."""

    id: UUID
    tenant_id: UUID | None
    name: str
    status: str
    attempts: int
    payload: dict[str, object]
    run_at: datetime
    locked_at: datetime | None
    locked_by: str | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime


class JobRetryResponse(BaseModel):
    """Acknowledgement that a dead or failed job was requeued."""

    id: UUID
    status: str
    attempts: int


def _redact_payload(payload: dict[str, object]) -> dict[str, object]:
    """Replace secret-shaped payload values with a short signature.

    A signature (rather than a fixed "[REDACTED]") still lets an operator
    confirm two jobs carried the same value, which matters for diagnosing a
    stuck mailbox sync or upload without ever showing the underlying token,
    secret or signed URL.
    """

    redacted: dict[str, object] = {}
    for key, value in payload.items():
        if any(part in key.lower() for part in _REDACTED_KEY_PARTS):
            digest = hashlib.sha256(str(value).encode()).hexdigest()[:16]
            redacted[key] = f"sha256:{digest}"
        else:
            redacted[key] = value
    return redacted


def _to_read(job: Job) -> JobRead:
    return JobRead(
        id=job.id,
        tenant_id=job.tenant_id,
        name=job.name,
        status=job.status,
        attempts=job.attempts,
        payload=_redact_payload(job.payload),
        run_at=job.run_at,
        locked_at=job.locked_at,
        locked_by=job.locked_by,
        last_error=job.last_error,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _visible(job: Job, principal: Principal) -> bool:
    """Whether ``principal`` may see or act on ``job``.

    A global job (``tenant_id`` is ``None``) has no tenant to match, so only
    an operator can reach it; an ordinary admin only ever sees their own
    tenant's jobs regardless of what they ask for.
    """

    return principal.is_operator or job.tenant_id == principal.tenant_id


def _effective_tenant_filter(principal: Principal, requested: UUID | None) -> UUID:
    """Resolve the tenant a list query is scoped to, enforcing the operator gate."""

    effective = requested if requested is not None else principal.tenant_id
    if effective != principal.tenant_id and not principal.is_operator:
        raise Forbidden("cross-tenant job access requires the operator flag")
    return effective


@router.get("/jobs", response_model=list[JobRead])
async def list_jobs(
    principal: Annotated[Principal, Depends(require(Permission.JOBS_ADMIN))],
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[str | None, Query(pattern=r"^[^\x00]*$")] = None,
    name: Annotated[str | None, Query(pattern=r"^[^\x00]*$")] = None,
    tenant_id: Annotated[UUID | None, Query()] = None,
) -> list[JobRead]:
    """List jobs, scoped to the caller's tenant unless they are an operator."""

    effective_tenant_id = _effective_tenant_filter(principal, tenant_id)
    statement = select(Job).where(Job.tenant_id == effective_tenant_id)
    if status is not None:
        statement = statement.where(Job.status == status)
    if name is not None:
        statement = statement.where(Job.name == name)
    statement = statement.order_by(Job.run_at.desc(), Job.id).limit(_LIST_LIMIT)
    rows = (await session.scalars(statement)).all()
    return [_to_read(row) for row in rows]


@router.get("/jobs/cron", response_model=list[CronRead])
async def list_cron(
    _: Annotated[Principal, Depends(require(Permission.JOBS_ADMIN))],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[Cron]:
    """List registered schedules and their latest evaluated slots."""

    return list((await session.scalars(select(Cron).order_by(Cron.name))).all())


@router.get("/jobs/{job_id}", response_model=JobRead)
async def get_job(
    job_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.JOBS_ADMIN))],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> JobRead:
    """Inspect one job, including its redacted payload."""

    job = await session.get(Job, job_id)
    if job is None or not _visible(job, principal):
        raise NotFound("job not found")
    return _to_read(job)


@router.post("/jobs/{job_id}/retry", response_model=JobRetryResponse)
async def retry_job(
    job_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.JOBS_ADMIN))],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> JobRetryResponse:
    """Requeue a dead or failed job. Refuses to touch a running job."""

    job = await session.get(Job, job_id)
    if job is None or not _visible(job, principal):
        raise NotFound("job not found")
    if job.status not in _RETRYABLE_STATUSES:
        raise Conflict("only a dead or failed job can be retried", type="job_not_retryable")

    before = {"status": job.status, "attempts": job.attempts}
    # session.get() above may have autobegun a transaction on this session;
    # with_tenant needs a transaction-free session so it can open its own
    # (see app/jobs/worker.py's _run_claimed for the same constraint). Only
    # commit when one is actually open: an unconditional commit() itself
    # autobegins a transaction just to immediately close it, which is enough
    # to trip with_tenant's own session.begin() a moment later.
    if session.in_transaction():
        await session.commit()

    if job.tenant_id is not None:
        async with with_tenant(session, job.tenant_id):
            # Mutating a persistent object autobegins a transaction, so this
            # has to happen after with_tenant's own session.begin(), not
            # before it, or begin() finds one already open and raises.
            job.status = "queued"
            job.attempts = 0
            await session.flush()
            after = {"status": job.status, "attempts": job.attempts}
            await audit(
                session,
                action="job.retried",
                entity_type="job",
                entity_id=job.id,
                before=before,
                after=after,
                actor=principal,
            )
    else:
        job.status = "queued"
        job.attempts = 0
        await session.flush()
        after = {"status": job.status, "attempts": job.attempts}
        # A global job has no tenant to open with with_tenant(), but the audit
        # row still needs a non-None guard token to pass assert_tenant_context.
        # Setting it to the job's own id (never read: global_row=True skips it,
        # and app.tenant_id is never SET on this connection) is what lets the
        # audit_log RLS policy's NULL-tenant branch accept the insert; see
        # app/jobs/queue.py's _audit_failure for the identical trick.
        guard_token = current_tenant_id.set(job.id)
        try:
            await audit(
                session,
                action="job.retried",
                entity_type="job",
                entity_id=job.id,
                before=before,
                after=after,
                actor=principal,
                global_row=True,
            )
            await session.commit()
        finally:
            current_tenant_id.reset(guard_token)

    return JobRetryResponse(id=job.id, status=job.status, attempts=job.attempts)


__all__ = ["router"]
