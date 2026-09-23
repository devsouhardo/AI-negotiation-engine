"""Extract contract constraints from indexed document pages."""

from collections.abc import Iterable
from typing import cast
from uuid import UUID

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.extract_contract import _PAGES_PER_REQUEST, extract
from app.ai.provider import Provider
from app.db.tenant import current_tenant_id
from app.integrations.pdf import Page
from app.jobs.pipeline import begin_pipeline_stage, finish_pipeline_stage
from app.jobs.registry import job
from app.logging import get_logger
from app.models.document import (
    Document,
    DocumentChunk,
    DocumentKind,
    DocumentStatus,
    set_status_and_audit,
)
from app.models.review import ReviewKind
from app.services.contract_ingest import persist_extraction
from app.services.review import route_to_review

_LONG_CONTRACT_PAGE_LIMIT = 40
_CLAUSE_QUERY = (
    "pricing | price | rate | minimum | volume | payment | pay | renewal | renew | "
    "termination | terminate | exclusive | exclusivity | adjustment | adjust | "
    "confidential | confidentiality | effective | expiry | expiration | notice"
)


def _provider(session: AsyncSession) -> Provider:
    """Build the shared model provider used by this job."""

    return Provider(session=session)


def _assemble_page(chunks: Iterable[DocumentChunk]) -> str:
    rows = sorted(chunks, key=lambda chunk: chunk.char_start)
    if not rows:
        return ""
    end = max(chunk.char_end for chunk in rows)
    if any(
        chunk.char_start < 0
        or chunk.char_end <= chunk.char_start
        or len(chunk.text) != chunk.char_end - chunk.char_start
        for chunk in rows
    ):
        raise ValueError("document chunk offsets do not match page text")
    characters: list[str | None] = [None] * end
    for chunk in rows:
        for offset, character in enumerate(chunk.text, start=chunk.char_start):
            previous = characters[offset]
            if previous is not None and previous != character:
                raise ValueError("overlapping document chunks disagree")
            characters[offset] = character
    if any(character is None for character in characters):
        raise ValueError("document chunks leave a gap in page text")
    return "".join(cast("str", character) for character in characters)


async def _page_count(session: AsyncSession, document: Document) -> int:
    value = document.meta.get("page_count")
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return int(
        await session.scalar(
            select(func.max(DocumentChunk.page)).where(DocumentChunk.document_id == document.id)
        )
        or 0
    )


async def _indexed_pages(session: AsyncSession, document: Document) -> list[int]:
    query = func.to_tsquery("simple", _CLAUSE_QUERY)
    rank = func.max(func.ts_rank(DocumentChunk.tsv, query)).label("retrieval_rank")
    rows = await session.execute(
        select(DocumentChunk.page, rank)
        .where(
            DocumentChunk.document_id == document.id,
            DocumentChunk.page.is_not(None),
            DocumentChunk.tsv.op("@@")(query),
        )
        .group_by(DocumentChunk.page)
        .order_by(desc("retrieval_rank"), DocumentChunk.page)
    )
    return [page for page, _ in rows.all() if page is not None]


async def _load_pages(
    session: AsyncSession,
    document: Document,
) -> tuple[list[Page], dict[int, str], dict[str, object]]:
    page_count = await _page_count(session, document)
    retrieval_order: list[int] | None = None
    if page_count > _LONG_CONTRACT_PAGE_LIMIT:
        retrieval_order = await _indexed_pages(session, document)
        selected_pages = retrieval_order
        if selected_pages:
            rows = await session.scalars(
                select(DocumentChunk)
                .where(
                    DocumentChunk.document_id == document.id,
                    DocumentChunk.page.in_(selected_pages),
                )
                .order_by(DocumentChunk.ordinal)
            )
            chunks = list(rows.all())
        else:
            chunks = []
        strategy = "retrieval_keyword_pages"
    else:
        rows = await session.scalars(
            select(DocumentChunk)
            .where(
                DocumentChunk.document_id == document.id,
                DocumentChunk.page.is_not(None),
            )
            .order_by(DocumentChunk.ordinal)
        )
        chunks = list(rows.all())
        selected_pages = sorted({chunk.page for chunk in chunks if chunk.page is not None})
        strategy = "all_pages"

    grouped: dict[int, list[DocumentChunk]] = {}
    for chunk in chunks:
        if chunk.page is not None:
            grouped.setdefault(chunk.page, []).append(chunk)
    order = retrieval_order if retrieval_order is not None else selected_pages
    page_texts: dict[int, str] = {}
    for page_number in order:
        text = _assemble_page(grouped.get(page_number, []))
        if text:
            page_texts[page_number] = text
    pages = [
        Page(number=number, text=page_texts[number], words=[])
        for number in order
        if number in page_texts
    ]
    page_batches = [
        [page.number for page in pages[start : start + _PAGES_PER_REQUEST]]
        for start in range(0, len(pages), _PAGES_PER_REQUEST)
    ]
    selection: dict[str, object] = {
        "strategy": strategy,
        "page_count": page_count,
        "selected_pages": [page.number for page in pages],
        "retrieval_ranked_pages": retrieval_order or [],
        "batches": page_batches,
    }
    return pages, page_texts, selection


async def _route_extract_review(
    session: AsyncSession,
    document: Document,
    *,
    reason: str,
) -> None:
    await set_status_and_audit(session, document, DocumentStatus.REVIEW, reason=reason)
    await route_to_review(
        session,
        kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
        subject_type="document",
        subject_id=document.id,
        reason=reason,
    )


@job("extract_contract")
async def extract_contract_job(  # noqa: PLR0911 -- early exits guard independent pipeline states
    session: AsyncSession, payload: dict[str, object]
) -> None:
    """Extract one contract document and persist only checked clause values."""

    raw_id = payload.get("document_id")
    if not isinstance(raw_id, str):
        get_logger().error("extract_contract payload has no document_id")
        return
    try:
        document_id = UUID(raw_id)
    except ValueError:
        get_logger().error("extract_contract payload has invalid document_id", document_id=raw_id)
        return

    document = await session.scalar(select(Document).where(Document.id == document_id))
    if document is None:
        get_logger().info("extract_contract skipped; document is gone", document_id=raw_id)
        return
    if (
        document.status != DocumentStatus.CLASSIFIED.value
        or document.kind != DocumentKind.CONTRACT.value
        or not begin_pipeline_stage(document, "extract", payload)
    ):
        return

    try:
        pages, page_texts, selection = await _load_pages(session, document)
    except ValueError as error:
        await _route_extract_review(
            session,
            document,
            reason=f"contract_page_reconstruction_failed:{error}",
        )
        await finish_pipeline_stage(
            session,
            document,
            "extract",
            payload,
            status="review",
            error="contract_page_reconstruction_failed",
        )
        return

    document.meta = {**document.meta, "contract_extraction": selection}
    if not pages:
        await _route_extract_review(session, document, reason="contract_pages_missing")
        await finish_pipeline_stage(
            session,
            document,
            "extract",
            payload,
            status="review",
            error="contract_pages_missing",
        )
        return

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("extract_contract requires tenant context")
    extraction = await extract(
        _provider(session),
        pages,
        case=str(document.id),
        subject=("document", document.id),
    )
    contract = await persist_extraction(session, document, extraction, page_texts)
    if contract is None:
        await finish_pipeline_stage(
            session,
            document,
            "extract",
            payload,
            status="review",
            error=str(document.meta.get("status_reason", "contract_review")),
        )
        return

    await set_status_and_audit(session, document, DocumentStatus.EXTRACTED)
    await finish_pipeline_stage(session, document, "extract", payload)
    await session.flush()


__all__ = ["extract_contract_job"]
