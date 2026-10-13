"""Stage selection, status tracking, and enqueueing for document pipelines."""

import hashlib
from collections.abc import Collection
from datetime import UTC, datetime
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.queue import enqueue
from app.jobs.registry import job
from app.models.document import (
    TABULAR_MIMES,
    Document,
    DocumentKind,
    DocumentSource,
    DocumentStatus,
)
from app.models.job import Job
from app.models.review import ReviewKind
from app.services.review import route_to_review
from app.services.sender_verification import verify_document_sender

_STAGE_TO_JOB = {
    "parse": "parse_document",
    "sender_check": "verify_sender",
    "classify": "classify_document",
    "embed": "embed_document",
    "extract": "extract_document",
}
_JOB_TO_STAGE = {job_name: stage for stage, job_name in _STAGE_TO_JOB.items()}
_PIPELINE_DIGEST_KEY = "pipeline_sha256"
_EMAIL_MIME = "message/rfc822"


class QuarantinedDocument(Exception):  # noqa: N818
    """Raised when a stage handler is invoked on a quarantined document."""


async def ensure_not_quarantined(document: Document) -> None:
    """Guard against downstream stages running on a quarantined document."""
    if document.status == DocumentStatus.QUARANTINED.value:
        raise QuarantinedDocument(str(document.id))


def _pipeline(document: Document) -> dict[str, object]:
    value = document.meta.get("pipeline")
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _stage_entry(document: Document, stage: str) -> dict[str, object]:
    value = _pipeline(document).get(stage)
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _set_stage(  # noqa: PLR0913 -- all recorded fields are explicit
    document: Document,
    stage: str,
    *,
    status: str,
    started_at: str | None = None,
    finished_at: str | None = None,
    error: str | None = None,
) -> None:
    pipeline = dict(_pipeline(document))
    previous = _stage_entry(document, stage)
    pipeline[stage] = {
        "status": status,
        "started_at": started_at
        if started_at is not None
        else cast("str | None", previous.get("started_at")),
        "finished_at": finished_at,
        "error": error,
    }
    document.meta = {**document.meta, "pipeline": pipeline}


def _digest(document: Document) -> str:
    value = document.meta.get(_PIPELINE_DIGEST_KEY)
    return value if isinstance(value, str) and value else document.sha256


def _payload_digest(document: Document, payload: dict[str, object] | None) -> str | None:
    current = _digest(document)
    if payload is None:
        return current
    value = payload.get(_PIPELINE_DIGEST_KEY)
    if isinstance(value, str) and value != current:
        return None
    return current


def _is_email_document(document: Document) -> bool:
    email_sources = {
        DocumentSource.EMAIL.value,
        DocumentSource.GMAIL.value,
        DocumentSource.GRAPH.value,
    }
    return document.source in email_sources and (
        document.mime == _EMAIL_MIME or document.kind == DocumentKind.EMAIL.value
    )


def next_stage(document: Document) -> str | None:  # noqa: PLR0911 -- one branch per pipeline state
    """Return the next registered job name for a document, if one is allowed."""
    if document.status in {
        DocumentStatus.REVIEW.value,
        DocumentStatus.QUARANTINED.value,
        DocumentStatus.FAILED.value,
        DocumentStatus.EXTRACTED.value,
    }:
        return None
    if document.status == DocumentStatus.RECEIVED.value:
        return _STAGE_TO_JOB["parse"]
    if document.status == DocumentStatus.PARSED.value:
        sender_status = document.sender_status
        sender_stage = _stage_entry(document, "sender_check")
        if (
            _is_email_document(document)
            and sender_status == "unchecked"
            and sender_stage.get("status") != "completed"
        ):
            return _STAGE_TO_JOB["sender_check"]
        return _STAGE_TO_JOB["classify"]
    if document.status == DocumentStatus.CLASSIFIED.value:
        # A spreadsheet waits here, classified and ready to map (#597).
        if document.kind == DocumentKind.EMAIL.value or document.mime in TABULAR_MIMES:
            return None
        embed_stage = _stage_entry(document, "embed")
        if embed_stage.get("status") == "completed":
            if _stage_entry(document, "extract").get("status") == "completed":
                return None
            return _STAGE_TO_JOB["extract"]
        return _STAGE_TO_JOB["embed"]
    return None


def begin_pipeline_stage(
    document: Document,
    stage: str,
    payload: dict[str, object] | None = None,
) -> bool:
    """Record stage start and reject jobs from an older forced pipeline run."""
    digest = _payload_digest(document, payload)
    if digest is None:
        return False
    if _stage_entry(document, stage).get("status") in {"completed", "review", "dead"}:
        return False
    document.meta = {**document.meta, _PIPELINE_DIGEST_KEY: digest}
    _set_stage(
        document,
        stage,
        status="running",
        started_at=_now(),
        finished_at=None,
        error=None,
    )
    return True


async def _enqueue_stage(
    session: AsyncSession,
    document: Document,
    job_name: str,
    digest: str,
) -> Job | None:
    stage = _JOB_TO_STAGE[job_name]
    _set_stage(
        document,
        stage,
        status="queued",
        finished_at=None,
        error=None,
    )
    await session.flush()
    return await enqueue(
        session,
        job_name,
        {
            "document_id": str(document.id),
            "sha256": document.sha256,
            _PIPELINE_DIGEST_KEY: digest,
        },
        idempotency_key=f"{stage}:{document.id}:{digest}",
        tenant_id=document.tenant_id,
    )


async def finish_pipeline_stage(  # noqa: PLR0913 -- stage completion requires its full context
    session: AsyncSession,
    document: Document,
    stage: str,
    payload: dict[str, object] | None = None,
    *,
    status: str = "completed",
    error: str | None = None,
) -> Job | None:
    """Finish one stage and enqueue its next job in the same transaction."""
    digest = _payload_digest(document, payload)
    if digest is None:
        return None
    previous = _stage_entry(document, stage)
    started_at = previous.get("started_at")
    _set_stage(
        document,
        stage,
        status=status,
        started_at=started_at if isinstance(started_at, str) else _now(),
        finished_at=_now(),
        error=error,
    )
    job_name = next_stage(document)
    if job_name is None:
        await session.flush()
        return None
    return await _enqueue_stage(session, document, job_name, digest)


async def start_pipeline(
    session: AsyncSession,
    document: Document,
    *,
    force: bool = False,
    keep: Collection[str] = (),
) -> Job | None:
    """Enqueue the next document stage once, or start a new forced run.

    A forced run clears the recorded stages except the completed ones named in ``keep``,
    which it does not repeat (a kind change keeps parse, sender_check and embed).
    """
    current_pipeline = _pipeline(document)
    has_started = bool(current_pipeline) or _PIPELINE_DIGEST_KEY in document.meta
    if has_started and not force:
        return None
    if force:
        digest = hashlib.sha256(f"{document.sha256}:{uuid4()}".encode()).hexdigest()
        kept = {stage: _stage_entry(document, stage) for stage in keep}
        document.meta = {
            **document.meta,
            "pipeline": {
                stage: entry for stage, entry in kept.items() if entry.get("status") == "completed"
            },
            _PIPELINE_DIGEST_KEY: digest,
        }
    else:
        digest = document.sha256
        document.meta = {**document.meta, _PIPELINE_DIGEST_KEY: digest}

    job_name = next_stage(document)
    if job_name is None:
        return None
    await session.flush()
    return await _enqueue_stage(session, document, job_name, digest)


async def record_dead_stage(
    session: AsyncSession,
    job_name: str,
    payload: dict[str, object],
    error: str,
) -> None:
    """Route a permanently failed stage to review after queue retries are spent."""
    stage = _JOB_TO_STAGE.get(job_name)
    raw_id = payload.get("document_id")
    if stage is None or not isinstance(raw_id, str):
        return
    try:
        document_id = UUID(raw_id)
    except ValueError:
        return
    document = await session.scalar(select(Document).where(Document.id == document_id))
    if document is None:
        return
    previous = _stage_entry(document, stage)
    started_at = previous.get("started_at")
    _set_stage(
        document,
        stage,
        status="dead",
        started_at=started_at if isinstance(started_at, str) else _now(),
        finished_at=_now(),
        error=error,
    )
    reason = f"stage_dead:{stage}"
    from app.models.document import set_status_and_audit  # noqa: PLC0415

    await set_status_and_audit(session, document, DocumentStatus.REVIEW, reason=reason)
    await route_to_review(
        session,
        kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
        subject_type="document",
        subject_id=document.id,
        reason=reason,
    )


@job("verify_sender")
async def verify_sender_job(session: AsyncSession, payload: dict[str, object]) -> None:
    """Verify an email sender, then enqueue classification when allowed."""
    raw_id = payload.get("document_id")
    if not isinstance(raw_id, str):
        return
    try:
        document_id = UUID(raw_id)
    except ValueError:
        return
    document = await session.scalar(select(Document).where(Document.id == document_id))
    if document is None or not begin_pipeline_stage(document, "sender_check", payload):
        return
    await verify_document_sender(session, document_id)
    await finish_pipeline_stage(session, document, "sender_check", payload)


__all__ = [
    "QuarantinedDocument",
    "begin_pipeline_stage",
    "ensure_not_quarantined",
    "finish_pipeline_stage",
    "next_stage",
    "record_dead_stage",
    "start_pipeline",
    "verify_sender_job",
]
