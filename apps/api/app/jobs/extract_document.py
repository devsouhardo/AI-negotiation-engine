"""Extract a classified quote or invoice into ledger rows, or route it to review.

The pipeline enqueues ``extract_document`` after embedding; it dispatches by
document kind to ``extract_quote`` or ``extract_invoice`` (also registered
on their own so a document can be re-extracted directly). The model only
proposes; ``app.rules.quote_checks`` decides what is real, and
``app.services.quote_ingest`` writes it. Anything else lands in review with
its reason and the proposal kept on ``document.meta["extraction"]`` for the
reviewer, so nothing the model said is ever the system of record.
"""

from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.errors import ModelRefused
from app.ai.extract_quote import extract_invoice, extract_quote
from app.ai.provider import Provider
from app.jobs import embed_document
from app.jobs.pipeline import begin_pipeline_stage, finish_pipeline_stage
from app.jobs.queue import enqueue
from app.jobs.registry import job
from app.logging import get_logger
from app.models.document import (
    Document,
    DocumentKind,
    DocumentStatus,
    SupplierMatch,
    set_status_and_audit,
)
from app.models.review import ReviewKind
from app.rules.quote_checks import post_check, settle
from app.schemas.quote_extraction import Extraction, PageText
from app.services import quote_ingest
from app.services.line_classification import classify_lines
from app.services.review import route_to_review

type Extractor[E: Extraction] = Callable[[Provider, Document, list[PageText]], Awaitable[E]]
type Persister[E: Extraction] = Callable[..., Awaitable[quote_ingest.Persisted]]


def _provider(session: AsyncSession) -> Provider:
    """Build the provider used by this job's model call; a test seam."""

    return Provider(session=session)


async def _reload(session: AsyncSession, document: Document) -> None:
    """Flush pending changes, then reload: an UPDATE expires the onupdate timestamp,
    and the status audit snapshots every column synchronously."""

    await session.flush()
    await session.refresh(document)


async def _review(
    session: AsyncSession, document: Document, payload: dict[str, object], reason: str
) -> None:
    await _reload(session, document)
    await set_status_and_audit(session, document, DocumentStatus.REVIEW, reason=reason)
    await route_to_review(
        session,
        kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
        subject_type="document",
        subject_id=document.id,
        reason=reason,
    )
    await finish_pipeline_stage(
        session, document, "extract", payload, status="review", error=reason
    )


async def _run[E: Extraction](  # noqa: PLR0913 -- extraction and classification seams are explicit
    session: AsyncSession,
    document: Document,
    payload: dict[str, object],
    *,
    extract: Extractor[E],
    persist: Persister[E],
    classify_line_types: bool = False,
) -> None:
    pages = [
        PageText(number=page.number, text=page.text)
        for page in await embed_document.pages_for_document(document)
    ]
    if not pages:
        await _review(session, document, payload, "no_text")
        return
    try:
        provider = _provider(session)
        proposal = await extract(provider, document, pages)
    except ModelRefused:
        await _review(session, document, payload, "model_refused")
        return

    failures = post_check(proposal, pages)
    document.meta = {
        **document.meta,
        "extraction": proposal.model_dump(mode="json"),
        "extraction_failures": [f"line {f.line_no}: {f.code} ({f.detail})" for f in failures],
    }
    if failures:
        codes = sorted({failure.code for failure in failures})
        await _review(session, document, payload, f"extraction_checks: {', '.join(codes)}")
        return

    settled = settle(proposal, pages)
    document.meta = {**document.meta, "extraction": settled.model_dump(mode="json")}
    if not settled.lines:
        await _review(session, document, payload, "no_lines")
        return
    if classify_line_types:
        await classify_lines(session, provider, settled.lines, subject_id=document.id)
        document.meta = {**document.meta, "extraction": settled.model_dump(mode="json")}
    supplier_id = await quote_ingest.resolve_supplier(session, document, settled.supplier_name)
    if supplier_id is None:
        await _review(session, document, payload, "supplier_unresolved")
        return
    if document.supplier_id is None:
        # The supplier the file names, recorded on the document with how it matched (#784).
        document.supplier_id = supplier_id
        document.meta = {**document.meta, "supplier_match": SupplierMatch.FILE.value}

    result = await persist(session, document, settled, supplier_id=supplier_id)
    if result.quote is None and result.invoice is None:
        skips = "; ".join(f"line {s.line_no}: {s.reason}" for s in result.skipped)
        await _review(session, document, payload, f"nothing_persistable: {skips}")
        return
    if result.skipped:
        skips = "; ".join(f"line {s.line_no}: {s.reason}" for s in result.skipped)
        await route_to_review(
            session,
            kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
            subject_type="document",
            subject_id=document.id,
            reason=f"lines_skipped: {skips}",
        )
    await _reload(session, document)
    await set_status_and_audit(session, document, DocumentStatus.EXTRACTED)
    await finish_pipeline_stage(session, document, "extract", payload)
    await session.flush()


async def _document_to_extract(
    session: AsyncSession, payload: dict[str, object], job_name: str
) -> Document | None:
    raw_id = payload.get("document_id")
    if not isinstance(raw_id, str):
        get_logger().error(f"{job_name} payload has no document_id")
        return None
    try:
        document_id = UUID(raw_id)
    except ValueError:
        get_logger().error(f"{job_name} payload has invalid document_id", document_id=raw_id)
        return None
    document = await session.scalar(select(Document).where(Document.id == document_id))
    if document is None:
        get_logger().info(f"{job_name} skipped; document is gone", document_id=raw_id)
        return None
    if (
        document.status != DocumentStatus.CLASSIFIED.value
        or document.kind == DocumentKind.EMAIL.value
        or not begin_pipeline_stage(document, "extract", payload)
    ):
        return None
    return document


@job("extract_quote")
async def extract_quote_job(session: AsyncSession, payload: dict[str, object]) -> None:
    """Extract one classified quote document."""

    document = await _document_to_extract(session, payload, "extract_quote")
    if document is not None:
        await _run(
            session,
            document,
            payload,
            extract=extract_quote,
            persist=quote_ingest.persist_quote,
            classify_line_types=True,
        )


@job("extract_invoice")
async def extract_invoice_job(session: AsyncSession, payload: dict[str, object]) -> None:
    """Extract one classified invoice document."""

    document = await _document_to_extract(session, payload, "extract_invoice")
    if document is not None:
        await _run(
            session,
            document,
            payload,
            extract=extract_invoice,
            persist=quote_ingest.persist_invoice,
        )


@job("extract_document")
async def extract_document(session: AsyncSession, payload: dict[str, object]) -> None:
    """Pipeline entry: dispatch by kind; a kind without an extractor just finishes."""

    document = await _document_to_extract(session, payload, "extract_document")
    if document is None:
        return
    if document.kind == DocumentKind.CONTRACT.value:
        # #498's extractor runs as its own job; it re-enters the extract stage itself.
        raw_digest = payload.get("pipeline_sha256")
        digest = raw_digest if isinstance(raw_digest, str) else None
        await enqueue(
            session,
            "extract_contract",
            payload,
            idempotency_key=f"extract_contract:{document.id}:{digest or document.sha256}",
            tenant_id=document.tenant_id,
        )
        await session.flush()
        return
    if document.kind == DocumentKind.QUOTE.value:
        await _run(
            session,
            document,
            payload,
            extract=extract_quote,
            persist=quote_ingest.persist_quote,
            classify_line_types=True,
        )
        return
    if document.kind == DocumentKind.INVOICE.value:
        await _run(
            session,
            document,
            payload,
            extract=extract_invoice,
            persist=quote_ingest.persist_invoice,
        )
        return
    # Nothing to extract from this kind (a PO, an "other" document): the stage is
    # done, the document stays classified, and nobody is asked to review it (#597).
    await finish_pipeline_stage(session, document, "extract", payload)
    await session.flush()


__all__ = ["extract_document", "extract_invoice_job", "extract_quote_job"]
