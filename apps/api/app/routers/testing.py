"""Test-only endpoints, mounted only when ``ENV`` is ``local`` or ``staging``.

``GET /testing/ping`` and ``GET /testing/seed-status`` let e2e (issue 291)
refuse to run against anything that looks like production before it does
anything else -- see ``e2e/helpers/guard.ts`` and ``global-setup.ts``.
``POST /testing/run-jobs`` drains the job queue to exhaustion, synchronously,
in this request, so e2e never sleeps waiting for the worker container.
``POST /testing/reseed`` puts the seeded tenant back to exactly the dataset.
``POST /testing/contract-alerts`` queues the daily ``contract_alerts`` cron for the
seeded tenant, which nothing else runs in e2e; drain it with ``run-jobs``.
``PUT``/``DELETE /testing/fx-rate`` let e2e insert and remove one global ECB
rate row directly (issue 514): the seeded Delta Gloves EUR quote line needs a
real ECB-sourced rate to normalize, and there is no other way to put one in
deterministically without growing the shared seed's global FX_RATES tuple
per test (see ``app/seed/harbor_fresh.py``'s own comment on that tuple).
"""

import asyncio
import time
from datetime import date
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.engine import get_engine
from app.db.session import SessionLocal, get_session
from app.db.tenant import with_tenant
from app.jobs.queue import dequeue, enqueue
from app.jobs.registry import handlers
from app.jobs.worker import Worker
from app.models.fx import FxRate
from app.models.job import Job
from app.models.tenant import Tenant
from app.schemas.base import Numeric18_8

router = APIRouter(prefix="/testing", tags=["testing"])

# Matches `make seed TENANT=harbor-fresh` (Makefile default) and the CLAUDE.md
# "make seed # Harbor Fresh Foods dataset" contract; the same slug staging's
# seed (issue 286) uses.
_SEEDED_TENANT_SLUG = "harbor-fresh"

_job_modules_imported = False


def _import_job_modules() -> None:
    """Import every job module once, for its handler-registration side effect.

    The API process never imports these on its own -- only ``app.worker``'s
    entrypoint does -- so without this, ``run_jobs`` below would find no
    handlers to dispatch to.
    """

    global _job_modules_imported  # noqa: PLW0603 -- import-once guard, same shape as a cache
    if _job_modules_imported:
        return
    import app.jobs.classify_document  # noqa: PLC0415
    import app.jobs.classify_reply  # noqa: PLC0415 -- imported lazily so a prod boot never pays for it
    import app.jobs.cleanup  # noqa: PLC0415
    import app.jobs.contract_alerts  # noqa: PLC0415
    import app.jobs.draft_ask  # noqa: PLC0415
    import app.jobs.embed_document  # noqa: PLC0415
    import app.jobs.extract_contract  # noqa: PLC0415
    import app.jobs.extract_document  # noqa: PLC0415
    import app.jobs.fx  # noqa: PLC0415
    import app.jobs.handlers  # noqa: PLC0415
    import app.jobs.import_tabular  # noqa: PLC0415
    import app.jobs.normalize  # noqa: PLC0415
    import app.jobs.parse_document  # noqa: PLC0415
    import app.jobs.pipeline  # noqa: PLC0415
    import app.jobs.realize_savings  # noqa: PLC0415
    import app.jobs.retention  # noqa: PLC0415
    import app.jobs.scan_opportunities  # noqa: PLC0415
    import app.jobs.supplier_score  # noqa: PLC0415
    import app.jobs.tenant_delete  # noqa: PLC0415
    import app.jobs.tenant_export  # noqa: PLC0415
    import app.jobs.weekly_digest  # noqa: PLC0415, F401 -- side-effect import registers job handlers

    _job_modules_imported = True


@router.get("/ping")
async def ping(settings: Annotated[Settings, Depends(get_settings)]) -> dict[str, object]:
    """Liveness for the test-only router itself; its presence is the ENV proof."""

    return {"ok": True, "env": settings.ENV}


class SeedStatus(BaseModel):
    """Whether the Harbor Fresh Foods dataset has been seeded."""

    seeded: bool
    tenant: str | None = None


@router.get("/seed-status", response_model=SeedStatus)
async def seed_status(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> SeedStatus:
    tenant = await session.scalar(select(Tenant).where(Tenant.slug == _SEEDED_TENANT_SLUG))
    if tenant is None:
        return SeedStatus(seeded=False)
    return SeedStatus(seeded=True, tenant=tenant.name)


@router.post("/reseed", status_code=204, include_in_schema=False)
async def reseed() -> None:
    """Put the Harbor Fresh tenant back to exactly the seed.

    Each e2e flow spec calls this first, so none depends on what an earlier
    spec created or walked. Out of the OpenAPI document on purpose: the
    contract and cross-tenant fuzz suites must never wipe a database.
    """

    # Imported here so a production boot never loads the dataset module.
    from app.seed.harbor_fresh import reseed_tenant  # noqa: PLC0415

    await reseed_tenant(_SEEDED_TENANT_SLUG)


@router.post("/contract-alerts", status_code=204, include_in_schema=False)
async def enqueue_contract_alerts(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Queue the daily contract alerts cron for the seeded tenant only."""

    tenant = await session.scalar(select(Tenant).where(Tenant.slug == _SEEDED_TENANT_SLUG))
    if tenant is None:
        return
    # A fresh key per call: the job's own review-item dedupe keeps reruns idempotent.
    await enqueue(session, "contract_alerts", {}, f"e2e-contract-alerts:{uuid4()}", tenant.id)
    await session.commit()


class FxRateWrite(BaseModel):
    """One global ECB reference rate an e2e test wants to insert directly."""

    rate_date: date
    quote: str
    rate: Numeric18_8 = Field(gt=0)


async def _reenqueue_currency(session: AsyncSession, currency: str) -> None:
    """Renormalize every line an ECB rate for ``currency`` can affect.

    A ``quote`` row (e.g. ``USD``) prices lines quoted directly in that
    currency *and* EUR-denominated lines converting to a non-EUR base, since
    EUR itself always resolves as identity and the ratio is what matters
    (``app.rules.fx.convert``). Rescan both currency scopes rather than
    guessing which one the caller meant.
    """

    tenant = await session.scalar(select(Tenant).where(Tenant.slug == _SEEDED_TENANT_SLUG))
    # The lookup above autobegins a transaction; close it before ``with_tenant``
    # opens its own, or ``session.begin()`` raises "already begun".
    await session.commit()
    if tenant is None:
        return
    from app.services.normalization import enqueue_renormalize  # noqa: PLC0415

    currencies = {currency, "EUR"}
    async with with_tenant(session, tenant.id) as scoped:
        for one_currency in currencies:
            await enqueue_renormalize(scoped, currency=one_currency)


@router.put("/fx-rate", status_code=204, include_in_schema=False)
async def put_fx_rate(
    payload: FxRateWrite,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Upsert one global ECB rate row directly, bypassing the real ECB fetch.

    e2e-only: a tenant override (``PUT /fx/overrides/{currency}``) would
    render "Override" rather than "ECB" wherever a comparison surfaces its
    source, so the seeded EUR quote line needs a real global rate instead.
    """

    quote = payload.quote.upper()
    statement = (
        insert(FxRate)
        .values(rate_date=payload.rate_date, quote=quote, rate=payload.rate)
        .on_conflict_do_update(
            index_elements=[FxRate.rate_date, FxRate.quote],
            set_={"rate": payload.rate},
        )
    )
    await session.execute(statement)
    await session.commit()
    await _reenqueue_currency(session, quote)


@router.delete("/fx-rate/{rate_date}/{quote}", status_code=204, include_in_schema=False)
async def delete_fx_rate(
    rate_date: date,
    quote: str,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Remove one global rate row an e2e test inserted, and re-enqueue."""

    normalized_quote = quote.upper()
    row = await session.get(FxRate, {"rate_date": rate_date, "quote": normalized_quote})
    if row is not None:
        await session.delete(row)
        await session.commit()
    await _reenqueue_currency(session, normalized_quote)


class RunJobsResponse(BaseModel):
    """How many jobs this drain actually ran."""

    ran: int


# A real worker may be running beside the API (CI starts one). Its claimed job
# is invisible to dequeue but not finished, and may enqueue follow-ons when it
# is; wait for it rather than returning while the pipeline is still moving.
_BUSY_POLL_SECONDS = 0.2
_BUSY_TIMEOUT_SECONDS = 120.0


async def _drain(worker: Worker, names: list[str]) -> int:
    engine = get_engine()
    ran = 0
    while True:
        async with SessionLocal(bind=engine) as session, session.begin():
            claimed = await dequeue(session, worker.worker_id, names)
        if claimed is None:
            return ran
        job_id = claimed.id
        async with SessionLocal(bind=engine) as session:
            job = await session.get(Job, job_id)
            if job is None:
                continue
            await session.commit()
            await worker.process_job(session, job)
        ran += 1


async def _held_elsewhere(worker_id: str, names: list[str]) -> int:
    # A due job still "queued" after our drain is one another worker has locked
    # mid-claim (dequeue skips locked rows) and not yet committed as running.
    async with SessionLocal(bind=get_engine()) as session:
        count = await session.scalar(
            select(func.count())
            .select_from(Job)
            .where(
                or_(
                    (Job.status == "running") & (Job.locked_by != worker_id),
                    (Job.status == "queued") & (Job.run_at <= func.now()) & Job.name.in_(names),
                )
            )
        )
    return int(count or 0)


@router.post("/run-jobs", response_model=RunJobsResponse)
async def run_jobs() -> RunJobsResponse:
    """Run every queued job to completion, the same way the worker would.

    Repeats claim-and-process until the queue is empty, mirroring
    ``app.jobs.worker.Worker``'s own dequeue/process pair exactly (including
    re-fetching the claimed job in a fresh, transaction-free session before
    ``process_job`` opens its own with ``with_tenant``) so a handler that
    enqueues a follow-on job (the import/parse/normalize/scan pipeline) is
    drained too, in the same call. A job another worker holds is waited for,
    then the queue is drained again, so the caller sees the whole chain done.
    """

    _import_job_modules()
    names = list(handlers().keys())
    if not names:
        return RunJobsResponse(ran=0)

    worker = Worker(worker_id="e2e-run-jobs")
    deadline = time.monotonic() + _BUSY_TIMEOUT_SECONDS
    ran = 0
    while True:
        drained = await _drain(worker, names)
        ran += drained
        if await _held_elsewhere(worker.worker_id, names) == 0:
            if drained == 0:
                return RunJobsResponse(ran=ran)
            continue
        if time.monotonic() > deadline:
            return RunJobsResponse(ran=ran)
        await asyncio.sleep(_BUSY_POLL_SECONDS)


__all__ = ["router"]
