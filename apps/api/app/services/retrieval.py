"""Tenant-scoped hybrid retrieval over searchable document chunks."""

from dataclasses import dataclass
from datetime import datetime
from time import monotonic
from uuid import UUID

from sqlalchemy import ColumnElement, bindparam, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import Embedder, VertexEmbedder
from app.ai.provider import Provider
from app.errors import ValidationFailed
from app.logging import get_logger
from app.models.document import (
    Document,
    DocumentChunk,
    DocumentKind,
    DocumentStatus,
    EmbeddingVector,
)

_RRF_CONSTANT = 60
_CANDIDATE_MULTIPLIER = 3
_EMBEDDING_DIMENSIONS = 1024


@dataclass(frozen=True, slots=True)
class HitDocument:
    """Document metadata attached to a retrieval hit."""

    kind: DocumentKind
    filename: str | None
    supplier_id: UUID | None


@dataclass(frozen=True, slots=True)
class Hit:
    """One fused vector/keyword retrieval result."""

    chunk_id: UUID
    document_id: UUID
    page: int | None
    text: str
    score: float
    document: HitDocument


@dataclass(slots=True)
class _FusedCandidate:
    chunk: DocumentChunk
    document: Document
    score: float = 0.0


def _embedder(session: AsyncSession) -> Embedder:
    """Build the production query embedder behind a test seam."""

    return VertexEmbedder(provider=Provider(session=session, call_kind="request"))


def _filters(
    *,
    supplier_id: UUID | None,
    kind: DocumentKind | None,
    document_id: UUID | None,
    since: datetime | None,
) -> list[ColumnElement[bool]]:
    filters: list[ColumnElement[bool]] = [
        Document.status != DocumentStatus.QUARANTINED.value,
    ]
    if supplier_id is not None:
        filters.append(Document.supplier_id == supplier_id)
    if kind is not None:
        filters.append(Document.kind == kind.value)
    if document_id is not None:
        filters.append(Document.id == document_id)
    if since is not None:
        filters.append(Document.created_at >= since)
    return filters


def _filter_names(
    *,
    supplier_id: UUID | None,
    kind: DocumentKind | None,
    document_id: UUID | None,
    since: datetime | None,
) -> list[str]:
    return [
        name
        for name, value in (
            ("supplier_id", supplier_id),
            ("kind", kind),
            ("document_id", document_id),
            ("since", since),
        )
        if value is not None
    ]


async def _record_query_embedding(
    embedder: Embedder,
    *,
    query: str,
    duration_ms: int,
    error: Exception | None = None,
) -> None:
    """Persist usage for the production embedder without coupling test fakes to accounting."""

    if not isinstance(embedder, VertexEmbedder):
        return
    input_tokens = getattr(embedder, "input_tokens", None)
    if not isinstance(input_tokens, int) or input_tokens <= 0:
        input_tokens = (len(query) + 3) // 4
    settings = embedder.settings
    await embedder.provider.record_embedding_usage(
        model=settings.AI_EMBED_MODEL or settings.AI_MODEL,
        subject=None,
        input_tokens=input_tokens,
        duration_ms=duration_ms,
        status="error" if error is not None else "ok",
        error=type(error).__name__ if error is not None else None,
        attempts=embedder.attempts,
    )


async def _embed_query(embedder: Embedder, query: str) -> list[float]:
    started = monotonic()
    try:
        vectors = await embedder.embed([query], "RETRIEVAL_QUERY")
    except Exception as error:
        await _record_query_embedding(
            embedder,
            query=query,
            duration_ms=int((monotonic() - started) * 1000),
            error=error,
        )
        raise
    await _record_query_embedding(
        embedder,
        query=query,
        duration_ms=int((monotonic() - started) * 1000),
    )
    if len(vectors) != 1 or len(vectors[0]) != _EMBEDDING_DIMENSIONS:
        raise RuntimeError("query embedding must contain exactly 1024 dimensions")
    return vectors[0]


def _fuse(
    vector_rows: list[tuple[DocumentChunk, Document]],
    keyword_rows: list[tuple[DocumentChunk, Document]],
    k: int,
) -> list[Hit]:
    fused: dict[UUID, _FusedCandidate] = {}
    for rows in (vector_rows, keyword_rows):
        for rank, (chunk, document) in enumerate(rows, start=1):
            candidate = fused.setdefault(chunk.id, _FusedCandidate(chunk=chunk, document=document))
            candidate.score += 1.0 / (_RRF_CONSTANT + rank)

    ordered = sorted(fused.values(), key=lambda item: (-item.score, item.chunk.id.hex))[:k]
    return [
        Hit(
            chunk_id=item.chunk.id,
            document_id=item.document.id,
            page=item.chunk.page,
            text=item.chunk.text,
            score=item.score,
            document=HitDocument(
                kind=DocumentKind(item.document.kind),
                filename=item.document.filename,
                supplier_id=item.document.supplier_id,
            ),
        )
        for item in ordered
    ]


async def search(  # noqa: PLR0913 -- filters are the public retrieval contract
    session: AsyncSession,
    query: str,
    k: int = 8,
    *,
    supplier_id: UUID | None = None,
    kind: DocumentKind | None = None,
    document_id: UUID | None = None,
    since: datetime | None = None,
) -> list[Hit]:
    """Fuse vector and keyword ranks; PostgreSQL RLS supplies tenant isolation."""

    normalized_query = query.strip()
    if not normalized_query:
        raise ValidationFailed("Search query must not be empty")
    if k < 1:
        raise ValidationFailed("Search result count must be positive")

    started = monotonic()
    filter_names = _filter_names(
        supplier_id=supplier_id,
        kind=kind,
        document_id=document_id,
        since=since,
    )
    try:
        filters = _filters(
            supplier_id=supplier_id,
            kind=kind,
            document_id=document_id,
            since=since,
        )
        common = select(DocumentChunk, Document).join(
            Document, Document.id == DocumentChunk.document_id
        )

        # Avoid a model call when the filtered tenant scope contains no chunks.
        has_candidates = await session.scalar(
            select(DocumentChunk.id)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(*filters)
            .limit(1)
        )
        if has_candidates is None:
            return []

        query_vector = await _embed_query(_embedder(session), normalized_query)
        candidate_limit = k * _CANDIDATE_MULTIPLIER
        embedding_param = bindparam(
            "query_embedding",
            value=query_vector,
            type_=EmbeddingVector(_EMBEDDING_DIMENSIONS),
        )
        vector_distance = DocumentChunk.embedding.op("<=>")(embedding_param)
        vector_result = await session.execute(
            common.where(
                *filters,
                DocumentChunk.embedding.is_not(None),
            )
            .order_by(vector_distance, DocumentChunk.id)
            .limit(candidate_limit)
        )
        vector_rows = [(chunk, document) for chunk, document in vector_result.tuples().all()]

        text_query = func.plainto_tsquery(
            "simple", bindparam("keyword_query", value=normalized_query)
        )
        keyword_result = await session.execute(
            common.where(
                *filters,
                DocumentChunk.tsv.op("@@")(text_query),
            )
            .order_by(func.ts_rank(DocumentChunk.tsv, text_query).desc(), DocumentChunk.id)
            .limit(candidate_limit)
        )
        keyword_rows = [(chunk, document) for chunk, document in keyword_result.tuples().all()]
        return _fuse(vector_rows, keyword_rows, k)
    finally:
        get_logger().info(
            "retrieval.search",
            k=k,
            filters=filter_names,
            latency_ms=int((monotonic() - started) * 1000),
        )


__all__ = ["Hit", "HitDocument", "search"]
