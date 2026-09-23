"""Chunk and embed raw document text into tenant-scoped searchable rows."""

import asyncio
import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from time import monotonic
from typing import Protocol
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.ai.chunking import Chunk, chunk_pages
from app.ai.embeddings import MAX_CONCURRENT_EMBED_REQUESTS, Embedder, VertexEmbedder
from app.ai.provider import Provider
from app.config import Settings, get_settings
from app.db.base import uuid7
from app.integrations.pdf import Page
from app.integrations.pdf import extract as extract_pdf
from app.integrations.storage import Storage, get_storage
from app.jobs.pipeline import begin_pipeline_stage, finish_pipeline_stage
from app.jobs.registry import job
from app.logging import get_logger
from app.models.document import Document, DocumentChunk, DocumentStatus

_PDF_MIME = "application/pdf"
_EMAIL_MIME = "message/rfc822"
_TABULAR_MIMES = frozenset(
    {
        "text/csv",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
    }
)
_EMBED_DIMS = 1024


class _HasOpenStream(Protocol):
    def open_stream(self, key: str) -> Iterator[bytes]: ...


def _storage() -> Storage:
    """Build the configured object storage client behind a test seam."""

    return get_storage(get_settings())


def _read_bytes(storage: _HasOpenStream, key: str) -> bytes:
    return b"".join(storage.open_stream(key))


async def _pages_for_document(document: Document) -> list[Page]:
    """Return source text only for supported unstructured document types."""

    if document.mime in _TABULAR_MIMES:
        return []
    if document.mime == _EMAIL_MIME:
        raw_text = document.meta.get("text")
        return [Page(number=1, text=raw_text, words=[])] if isinstance(raw_text, str) else []
    if document.mime != _PDF_MIME:
        return []

    storage = _storage()
    data = await run_in_threadpool(_read_bytes, storage, document.storage_key)
    extracted = await run_in_threadpool(extract_pdf, data)
    return extracted.pages if extracted.has_text_layer else []


def _provider(session: AsyncSession, document: Document, settings: Settings) -> Provider:
    """Create the shared provider facade for this document's model usage."""

    return Provider(settings=settings, session=session, tenant_id=document.tenant_id)


def _embedder(provider: Provider, document: Document, settings: Settings) -> Embedder:
    """Build the production embedder behind the job's injectable test seam."""

    return VertexEmbedder(
        provider=provider,
        settings=settings,
        subject=("document", document.id),
    )


def _estimated_tokens(texts: list[str]) -> int:
    return sum((len(text) + 3) // 4 for text in texts)


def _input_tokens(embedder: Embedder, texts: list[str]) -> int:
    reported = getattr(embedder, "input_tokens", None)
    if isinstance(reported, int) and reported > 0:
        return reported
    return _estimated_tokens(texts)


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _batches[T](items: list[T], size: int) -> Iterator[list[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


@dataclass(frozen=True, slots=True)
class _EmbeddingOutcome:
    chunk: Chunk
    embedder: Embedder
    vector: list[float] | None
    input_tokens: int
    duration_ms: int
    error: Exception | None


async def _record_usage(  # noqa: PLR0913, PLR0917 -- accounting inputs are explicit
    provider: Provider,
    embedder: Embedder,
    settings: Settings,
    document: Document,
    texts: list[str],
    duration_ms: int,
    *,
    input_tokens: int | None = None,
    error: Exception | None = None,
) -> None:
    model = settings.AI_EMBED_MODEL or settings.AI_MODEL
    tokens = (
        input_tokens
        if input_tokens is not None and input_tokens > 0
        else _input_tokens(embedder, texts)
    )
    await provider.record_embedding_usage(
        model=model,
        subject=("document", document.id),
        input_tokens=tokens,
        duration_ms=duration_ms,
        status="error" if error is not None else "ok",
        error=str(error) if error is not None else None,
        attempts=embedder.attempts,
    )


async def _embed_single_chunks(
    session: AsyncSession,
    document: Document,
    missing: list[Chunk],
    provider: Provider,
    settings: Settings,
) -> dict[int, list[float]]:
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_EMBED_REQUESTS)

    async def embed_one(chunk: Chunk) -> _EmbeddingOutcome:
        embedder = _embedder(provider, document, settings)
        started = monotonic()
        try:
            async with semaphore:
                vectors = await embedder.embed([chunk.text], "RETRIEVAL_DOCUMENT")
            if len(vectors) != 1:
                raise RuntimeError("embedding vector count did not match chunk count")
            vector = vectors[0]
            if len(vector) != _EMBED_DIMS:
                raise RuntimeError(
                    f"embedding vector has {len(vector)} dimensions; expected {_EMBED_DIMS}"
                )
        except Exception as error:
            return _EmbeddingOutcome(
                chunk=chunk,
                embedder=embedder,
                vector=None,
                input_tokens=_input_tokens(embedder, [chunk.text]),
                duration_ms=int((monotonic() - started) * 1000),
                error=error,
            )
        return _EmbeddingOutcome(
            chunk=chunk,
            embedder=embedder,
            vector=vector,
            input_tokens=_input_tokens(embedder, [chunk.text]),
            duration_ms=int((monotonic() - started) * 1000),
            error=None,
        )

    outcomes = await asyncio.gather(*(embed_one(chunk) for chunk in missing))
    results: dict[int, list[float]] = {}
    for outcome in outcomes:
        await _record_usage(
            provider,
            outcome.embedder,
            settings,
            document,
            [outcome.chunk.text],
            outcome.duration_ms,
            input_tokens=outcome.input_tokens,
            error=outcome.error,
        )
        if outcome.error is not None:
            raise outcome.error
        if outcome.vector is None:
            raise RuntimeError("embedding request returned no vector")
        results[outcome.chunk.ordinal] = outcome.vector
    return results


async def _embed_missing(
    session: AsyncSession,
    document: Document,
    missing: list[Chunk],
    settings: Settings,
) -> dict[int, list[float]]:
    if settings.AI_EMBED_BATCH <= 0:
        raise RuntimeError("AI_EMBED_BATCH must be a positive integer")

    provider = _provider(session, document, settings)
    if settings.AI_EMBED_BATCH == 1 and len(missing) > 1:
        return await _embed_single_chunks(session, document, missing, provider, settings)

    embedder = _embedder(provider, document, settings)
    results: dict[int, list[float]] = {}
    for batch in _batches(missing, settings.AI_EMBED_BATCH):
        texts = [chunk.text for chunk in batch]
        started = monotonic()
        try:
            vectors = await embedder.embed(texts, "RETRIEVAL_DOCUMENT")
        except Exception as error:
            await _record_usage(
                provider,
                embedder,
                settings,
                document,
                texts,
                int((monotonic() - started) * 1000),
                error=error,
            )
            raise

        await _record_usage(
            provider,
            embedder,
            settings,
            document,
            texts,
            int((monotonic() - started) * 1000),
        )
        if len(vectors) != len(batch):
            raise RuntimeError("embedding vector count did not match chunk count")
        for chunk, vector in zip(batch, vectors, strict=True):
            if len(vector) != _EMBED_DIMS:
                raise RuntimeError(
                    f"embedding vector has {len(vector)} dimensions; expected {_EMBED_DIMS}"
                )
            results[chunk.ordinal] = vector
    return results


async def _upsert_chunks(  # noqa: PLR0913 -- rows and embedding state are distinct facts
    session: AsyncSession,
    document: Document,
    *,
    chunks: list[Chunk],
    hashes: dict[int, str],
    existing: dict[int, DocumentChunk],
    new_vectors: dict[int, list[float]],
) -> None:
    values: list[dict[str, object]] = []
    for chunk in chunks:
        previous = existing.get(chunk.ordinal)
        vector = new_vectors.get(chunk.ordinal)
        if vector is None and previous is not None:
            vector = previous.embedding
        if vector is None:
            raise RuntimeError(f"chunk {chunk.ordinal} has no embedding vector")
        values.append(
            {
                "id": previous.id if previous is not None else uuid7(),
                "tenant_id": document.tenant_id,
                "document_id": document.id,
                "page": chunk.page,
                "ordinal": chunk.ordinal,
                "char_start": chunk.char_start,
                "char_end": chunk.char_end,
                "text": chunk.text,
                "text_sha256": hashes[chunk.ordinal],
                "embedding": vector,
            }
        )

    if values:
        statement = insert(DocumentChunk).values(values)
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[DocumentChunk.document_id, DocumentChunk.ordinal],
                set_={
                    "page": statement.excluded.page,
                    "char_start": statement.excluded.char_start,
                    "char_end": statement.excluded.char_end,
                    "text": statement.excluded.text,
                    "text_sha256": statement.excluded.text_sha256,
                    "embedding": statement.excluded.embedding,
                    "updated_at": func.now(),
                },
            )
        )
    await session.execute(
        delete(DocumentChunk).where(
            DocumentChunk.document_id == document.id,
            DocumentChunk.ordinal >= len(chunks),
        )
    )


@job("embed_document")
async def embed_document(  # noqa: PLR0911 -- every rejected job input is a deliberate no-op
    session: AsyncSession, payload: dict[str, object]
) -> None:
    """Chunk and embed one document, reusing vectors with unchanged text."""

    raw_id = payload.get("document_id")
    if not isinstance(raw_id, str):
        get_logger().error("embed_document payload has no document_id")
        return
    try:
        document_id = UUID(raw_id)
    except ValueError:
        get_logger().error("embed_document payload has invalid document_id", document_id=raw_id)
        return

    document = await session.scalar(select(Document).where(Document.id == document_id))
    if document is None:
        get_logger().info("embed_document skipped; document is gone", document_id=raw_id)
        return
    if document.status == DocumentStatus.QUARANTINED.value:
        get_logger().info("embed_document skipped; document is quarantined", document_id=raw_id)
        return

    payload_sha = payload.get("sha256")
    if isinstance(payload_sha, str) and payload_sha != document.sha256:
        get_logger().info("embed_document skipped; document digest changed", document_id=raw_id)
        return
    if not begin_pipeline_stage(document, "embed", payload):
        return

    pages = await _pages_for_document(document)
    if not pages:
        get_logger().info("embed_document skipped; no text pages", document_id=raw_id)
        await finish_pipeline_stage(session, document, "embed", payload)
        return
    chunks = chunk_pages(pages)
    if not chunks:
        get_logger().info("embed_document skipped; no chunks", document_id=raw_id)
        await finish_pipeline_stage(session, document, "embed", payload)
        return

    existing_rows = list(
        (
            await session.scalars(
                select(DocumentChunk).where(DocumentChunk.document_id == document.id)
            )
        ).all()
    )
    existing = {row.ordinal: row for row in existing_rows}
    hashes = {chunk.ordinal: _text_hash(chunk.text) for chunk in chunks}
    missing = [
        chunk
        for chunk in chunks
        if (
            (row := existing.get(chunk.ordinal)) is None
            or row.text_sha256 != hashes[chunk.ordinal]
            or row.embedding is None
        )
    ]
    new_vectors = (
        await _embed_missing(session, document, missing, get_settings()) if missing else {}
    )
    await _upsert_chunks(
        session,
        document,
        chunks=chunks,
        hashes=hashes,
        existing=existing,
        new_vectors=new_vectors,
    )
    await finish_pipeline_stage(session, document, "embed", payload)
    await session.flush()


__all__ = ["embed_document"]
