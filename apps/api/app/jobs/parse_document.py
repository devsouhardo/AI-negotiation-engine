"""Parse stored documents by media type and persist bounded outcome metadata."""

from collections.abc import Iterator
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.integrations.email_parse import parse_eml, store_parsed
from app.integrations.pdf import PdfEncryptedError, PdfPageLimitError, PdfText
from app.integrations.pdf import extract as extract_pdf
from app.integrations.storage import Storage, get_storage
from app.integrations.tabular import parse as parse_tabular
from app.jobs.pipeline import begin_pipeline_stage, finish_pipeline_stage
from app.jobs.registry import job
from app.logging import get_logger
from app.models.document import TABULAR_MIMES, Document, DocumentStatus, set_status_and_audit
from app.models.review import ReviewKind
from app.services.review import route_to_review

_PDF_MIME = "application/pdf"
_EMAIL_MIME = "message/rfc822"


class _HasOpenStream(Protocol):
    def open_stream(self, key: str) -> Iterator[bytes]: ...


def _storage() -> Storage:
    """Build the production storage client behind a testable seam."""

    return get_storage(get_settings())


def _read_bytes(storage: _HasOpenStream, key: str) -> bytes:
    return b"".join(storage.open_stream(key))


async def _route_pdf_review(
    session: AsyncSession,
    document: Document,
    *,
    reason: str,
) -> None:
    await set_status_and_audit(session, document, DocumentStatus.REVIEW, reason)
    await route_to_review(
        session,
        kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
        subject_type="document",
        subject_id=document.id,
        reason=reason,
    )


async def _store_pdf_result(
    session: AsyncSession,
    document: Document,
    result: PdfText,
) -> None:
    document.meta = {
        **document.meta,
        "page_count": result.page_count,
        "has_text_layer": result.has_text_layer,
    }
    if not result.has_text_layer:
        await _route_pdf_review(session, document, reason="no_text_layer")
        return
    await set_status_and_audit(session, document, DocumentStatus.PARSED)


async def _parse_pdf(
    session: AsyncSession,
    document: Document,
    storage: _HasOpenStream,
) -> None:
    data = await run_in_threadpool(_read_bytes, storage, document.storage_key)
    try:
        result = await run_in_threadpool(extract_pdf, data)
    except PdfEncryptedError:
        await _route_pdf_review(session, document, reason="encrypted")
    except PdfPageLimitError as exc:
        document.meta = {**document.meta, "page_count": exc.page_count}
        await _route_pdf_review(session, document, reason="too_many_pages")
    except Exception as exc:  # pdfplumber exposes several parser exception classes
        error_class = type(exc).__name__
        get_logger().exception(
            "pdf extraction failed",
            document_id=str(document.id),
            error=error_class,
        )
        document.meta = {**document.meta, "error": error_class}
        await set_status_and_audit(session, document, DocumentStatus.FAILED)
    else:
        await _store_pdf_result(session, document, result)


async def _parse_tabular(
    session: AsyncSession,
    document: Document,
    storage: _HasOpenStream,
) -> None:
    parsed = await run_in_threadpool(parse_tabular, storage, document.storage_key)
    document.meta = {
        **document.meta,
        "columns": parsed.columns,
        "sheet_names": parsed.sheet_names,
    }
    await set_status_and_audit(session, document, DocumentStatus.PARSED)


async def _parse_email(
    session: AsyncSession,
    document: Document,
    storage: _HasOpenStream,
) -> None:
    data = await run_in_threadpool(_read_bytes, storage, document.storage_key)
    parsed = await run_in_threadpool(parse_eml, data)
    await store_parsed(session, document, parsed)


@job("parse_document")
async def parse_document(session: AsyncSession, payload: dict[str, object]) -> None:
    """Parse one received document, safely no-oping when a retry already ran."""

    raw_id = payload.get("document_id")
    if not isinstance(raw_id, str):
        get_logger().error("parse_document payload has no document_id")
        return
    try:
        document_id = UUID(raw_id)
    except ValueError:
        get_logger().error("parse_document payload has invalid document_id", document_id=raw_id)
        return

    # Locked, like classify: an email's sender check quarantines its attachments from
    # another job, and an unlocked parse would write parsed over that quarantine.
    document = await session.scalar(
        select(Document).where(Document.id == document_id).with_for_update()
    )
    if document is None:
        get_logger().info("parse_document skipped; document is gone", document_id=raw_id)
        return
    if document.status != DocumentStatus.RECEIVED.value:
        get_logger().info(
            "parse_document skipped; document already handled",
            document_id=raw_id,
            status=document.status,
        )
        return
    if not begin_pipeline_stage(document, "parse", payload):
        return

    storage = _storage()
    if document.mime == _PDF_MIME:
        await _parse_pdf(session, document, storage)
    elif document.mime in TABULAR_MIMES:
        await _parse_tabular(session, document, storage)
    elif document.mime == _EMAIL_MIME:
        await _parse_email(session, document, storage)
    else:
        document.meta = {**document.meta, "error": "UnsupportedMediaType"}
        await set_status_and_audit(session, document, DocumentStatus.FAILED)
    await finish_pipeline_stage(session, document, "parse", payload)
    await session.flush()


__all__ = ["parse_document"]
