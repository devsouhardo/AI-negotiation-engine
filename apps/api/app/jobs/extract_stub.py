"""Route documents to review until their kind has a real extractor."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.pipeline import begin_pipeline_stage, finish_pipeline_stage
from app.jobs.queue import enqueue
from app.jobs.registry import job
from app.logging import get_logger
from app.models.document import Document, DocumentKind, DocumentStatus, set_status_and_audit
from app.models.review import ReviewKind
from app.services.review import route_to_review


@job("extract_document")
async def extract_document(session: AsyncSession, payload: dict[str, object]) -> None:
    """Dispatch by kind; until extractors land, route the document to review."""
    raw_id = payload.get("document_id")
    if not isinstance(raw_id, str):
        get_logger().error("extract_document payload has no document_id")
        return
    try:
        document_id = UUID(raw_id)
    except ValueError:
        get_logger().error("extract_document payload has invalid document_id", document_id=raw_id)
        return

    document = await session.scalar(select(Document).where(Document.id == document_id))
    if document is None:
        get_logger().info("extract_document skipped; document is gone", document_id=raw_id)
        return
    if (
        document.status != DocumentStatus.CLASSIFIED.value
        or document.kind == DocumentKind.EMAIL.value
    ):
        return

    if not begin_pipeline_stage(document, "extract", payload):
        return
    if document.kind == DocumentKind.CONTRACT.value:
        digest = payload.get("pipeline_sha256")
        if not isinstance(digest, str):
            digest = document.sha256
        await enqueue(
            session,
            "extract_contract",
            payload,
            idempotency_key=f"extract_contract:{document.id}:{digest}",
            tenant_id=document.tenant_id,
        )
        await session.flush()
        return

    reason = "extractor_not_implemented"
    await set_status_and_audit(session, document, DocumentStatus.REVIEW, reason=reason)
    await route_to_review(
        session,
        kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
        subject_type="document",
        subject_id=document.id,
        reason=reason,
    )
    await finish_pipeline_stage(
        session,
        document,
        "extract",
        payload,
        status="review",
        error=reason,
    )
    await session.flush()


__all__ = ["extract_document"]
