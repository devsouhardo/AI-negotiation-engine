"""Build the per-row validation report for one import run and its rejected CSV.

Counts and reasons are computed from ``import_row`` directly rather than
trusted off the ``import_run`` counters, which are only synced every few
hundred rows while a run is still in progress. The rejected CSV is generated
on demand by re-reading the source document through the tabular parser and
streaming only the rows whose outcome was rejected, so a large file is never
held in memory at once.
"""

import csv
import io
from collections.abc import AsyncIterator
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.integrations.storage import Storage, get_storage
from app.integrations.tabular import parse as parse_tabular
from app.models.document import Document
from app.models.import_run import ImportRow, ImportRowOutcome, ImportRun
from app.models.job import Job

SAMPLE_REJECTIONS_LIMIT = 10


class RejectedSample(BaseModel):
    """One rejected row's position and reason, for the report's preview list."""

    model_config = ConfigDict(frozen=True)

    row_number: int
    reason: str | None


class ImportReport(BaseModel):
    """The validation report a buyer sees for one import run."""

    model_config = ConfigDict(frozen=True)

    status: str
    counts: dict[str, int]
    by_reason: dict[str, int]
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
    sample_rejections: list[RejectedSample]


def _storage_client() -> Storage:
    return get_storage(get_settings())


async def _outcome_counts(session: AsyncSession, import_run_id: UUID) -> dict[str, int]:
    result = await session.execute(
        select(ImportRow.outcome, func.count())
        .where(ImportRow.import_run_id == import_run_id)
        .group_by(ImportRow.outcome)
    )
    return {outcome: count for outcome, count in result.all()}


async def _reason_counts(session: AsyncSession, import_run_id: UUID) -> dict[str, int]:
    result = await session.execute(
        select(ImportRow.reason, func.count())
        .where(
            ImportRow.import_run_id == import_run_id,
            ImportRow.outcome == ImportRowOutcome.REJECTED.value,
        )
        .group_by(ImportRow.reason)
    )
    return {reason: count for reason, count in result.all() if reason is not None}


async def _sample_rejections(session: AsyncSession, import_run_id: UUID) -> list[RejectedSample]:
    rows = (
        await session.scalars(
            select(ImportRow)
            .where(
                ImportRow.import_run_id == import_run_id,
                ImportRow.outcome == ImportRowOutcome.REJECTED.value,
            )
            .order_by(ImportRow.row_index)
            .limit(SAMPLE_REJECTIONS_LIMIT)
        )
    ).all()
    return [RejectedSample(row_number=row.row_index, reason=row.reason) for row in rows]


async def _status(session: AsyncSession, run: ImportRun) -> str:
    if run.job_id is not None:
        job = await session.get(Job, run.job_id)
        if job is not None:
            return job.status
    return run.status


def _duration_ms(started_at: datetime | None, finished_at: datetime | None) -> int | None:
    if started_at is None or finished_at is None:
        return None
    return int((finished_at - started_at).total_seconds() * 1000)


async def report(session: AsyncSession, run: ImportRun) -> ImportReport:
    """Build the validation report for one import run from its row outcomes."""

    outcome_counts = await _outcome_counts(session, run.id)
    counts = {
        "rows": sum(outcome_counts.values()),
        "inserted": outcome_counts.get(ImportRowOutcome.INSERTED.value, 0),
        "updated": outcome_counts.get(ImportRowOutcome.UPDATED.value, 0),
        "skipped": outcome_counts.get(ImportRowOutcome.SKIPPED.value, 0),
        "rejected": outcome_counts.get(ImportRowOutcome.REJECTED.value, 0),
    }
    return ImportReport(
        status=await _status(session, run),
        counts=counts,
        by_reason=await _reason_counts(session, run.id),
        started_at=run.started_at,
        finished_at=run.finished_at,
        duration_ms=_duration_ms(run.started_at, run.finished_at),
        sample_rejections=await _sample_rejections(session, run.id),
    )


async def _rejected_reasons(session: AsyncSession, import_run_id: UUID) -> dict[int, str]:
    result = await session.execute(
        select(ImportRow.row_index, ImportRow.reason).where(
            ImportRow.import_run_id == import_run_id,
            ImportRow.outcome == ImportRowOutcome.REJECTED.value,
        )
    )
    return {row_index: reason for row_index, reason in result.all() if reason is not None}


def _cell_text(value: str | Decimal | date | list[str] | None) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, list):
        return ""
    return value


async def rejected_csv(session: AsyncSession, run: ImportRun) -> AsyncIterator[str]:
    """Stream the rejected rows of one run as CSV: original columns plus reason.

    Re-reads the source document through the tabular parser row by row and
    writes only the rows whose ``import_row`` outcome is rejected, so at most
    one row is ever held in memory.
    """

    reasons = await _rejected_reasons(session, run.id)
    document = await session.get(Document, run.document_id)
    if document is None:
        return

    storage = _storage_client()
    parsed = await run_in_threadpool(parse_tabular, storage, document.storage_key)

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([*parsed.columns, "reason"])
    yield buffer.getvalue()

    if not reasons:
        return

    last_row_index = max(reasons)
    for row_index, raw_row in enumerate(parsed.rows(), start=1):
        reason = reasons.get(row_index)
        if reason is not None:
            buffer.seek(0)
            buffer.truncate(0)
            values = [_cell_text(raw_row.get(column)) for column in parsed.columns]
            writer.writerow([*values, reason])
            yield buffer.getvalue()
        if row_index >= last_row_index:
            break


__all__ = ["ImportReport", "RejectedSample", "rejected_csv", "report"]
