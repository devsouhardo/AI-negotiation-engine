"""The embed_document job persists chunks and avoids repeated model calls."""

from hashlib import sha256
from uuid import uuid4

import pytest
from app.ai.embeddings import Embedder, EmbeddingTask, FakeEmbedder
from app.config import Settings
from app.db.tenant import with_tenant
from app.integrations.pdf import Page
from app.jobs.embed_document import embed_document
from app.jobs.queue import enqueue
from app.models.agent import AgentRun
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.models.tenant import Tenant
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


class SpyEmbedder(FakeEmbedder):
    """Fake vectors plus the sizes of each embedder request."""

    def __init__(self) -> None:
        super().__init__()
        self.batch_sizes: list[int] = []

    async def embed(self, texts: list[str], task: EmbeddingTask) -> list[list[float]]:
        self.batch_sizes.append(len(texts))
        return await super().embed(texts, task)


async def _document(
    db: AsyncSession,
    label: str,
    *,
    status: str = DocumentStatus.PARSED.value,
) -> tuple[Tenant, Document]:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Embed {label} {suffix}",
        auth_org_id=f"embed-{label}-{suffix}",
        slug=f"embed-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    document = Document.new(
        tenant_id=tenant.id,
        storage_key=f"tenants/{tenant.id}/documents/{suffix}/source.pdf",
        filename="source.pdf",
        mime="application/pdf",
        sha256=sha256(f"{label}-{suffix}".encode()).hexdigest(),
        status=status,
        meta={},
    )
    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
    return tenant, document


def _patch_inputs(
    monkeypatch: pytest.MonkeyPatch,
    embedder: Embedder,
    pages: list[Page],
    settings: Settings,
) -> None:
    async def load_pages(document: Document) -> list[Page]:
        del document
        return pages

    monkeypatch.setattr("app.jobs.embed_document.pages_for_document", load_pages)
    monkeypatch.setattr("app.jobs.embed_document._embedder", lambda session, doc, config: embedder)
    monkeypatch.setattr("app.jobs.embed_document.get_settings", lambda: settings)


@pytest.mark.asyncio
async def test_chunks_upserted_with_vectors_using_fake_embedder(
    db: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, document = await _document(db, "vectors")
    text = "Apex Foods supplies frozen chicken breast by the case. " * 20
    fake = FakeEmbedder()
    _patch_inputs(monkeypatch, fake, [Page(number=1, text=text, words=[])], settings)
    key = f"embed_document:{document.id}:{document.sha256}"

    async with with_tenant(db, tenant.id):
        queued = await enqueue(
            db,
            "embed_document",
            {"document_id": str(document.id), "sha256": document.sha256},
            idempotency_key=key,
            tenant_id=tenant.id,
        )
        duplicate = await enqueue(
            db,
            "embed_document",
            {"document_id": str(document.id), "sha256": document.sha256},
            idempotency_key=key,
            tenant_id=tenant.id,
        )
        await embed_document(db, {"document_id": str(document.id)})
        rows = list(
            (
                await db.scalars(
                    select(DocumentChunk)
                    .where(DocumentChunk.document_id == document.id)
                    .order_by(DocumentChunk.ordinal)
                )
            ).all()
        )
        run = await db.scalar(
            select(AgentRun).where(
                AgentRun.subject_id == document.id,
                AgentRun.kind == "embed",
            )
        )

    assert queued is not None
    assert queued.idempotency_key == key
    assert duplicate is None
    assert rows
    assert [row.ordinal for row in rows] == list(range(len(rows)))
    assert all(row.embedding is not None and len(row.embedding) == 1024 for row in rows)
    assert all(row.text_sha256 == sha256(row.text.encode()).hexdigest() for row in rows)
    assert run is not None
    assert run.input_tokens > 0
    assert run.output_tokens == 0
    assert run.subject_type == "document"
    assert run.subject_id == document.id


@pytest.mark.asyncio
async def test_rerun_skips_unchanged_chunks(
    db: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, document = await _document(db, "unchanged")
    fake = SpyEmbedder()
    _patch_inputs(
        monkeypatch,
        fake,
        [Page(number=1, text="Stable quote terms. " * 30, words=[])],
        settings,
    )

    async with with_tenant(db, tenant.id):
        await embed_document(db, {"document_id": str(document.id)})
        first_call_count = len(fake.batch_sizes)
        first_vectors = list(
            (
                await db.scalars(
                    select(DocumentChunk.embedding).where(DocumentChunk.document_id == document.id)
                )
            ).all()
        )
        await embed_document(db, {"document_id": str(document.id)})
        second_call_count = len(fake.batch_sizes)
        second_vectors = list(
            (
                await db.scalars(
                    select(DocumentChunk.embedding).where(DocumentChunk.document_id == document.id)
                )
            ).all()
        )

    assert first_call_count > 0
    assert second_call_count == first_call_count
    assert second_vectors == first_vectors


@pytest.mark.asyncio
async def test_quarantined_document_skipped(
    db: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, document = await _document(db, "quarantined", status=DocumentStatus.QUARANTINED.value)
    fake = SpyEmbedder()
    _patch_inputs(
        monkeypatch,
        fake,
        [Page(number=1, text="Private supplier content", words=[])],
        settings,
    )

    async with with_tenant(db, tenant.id):
        await embed_document(db, {"document_id": str(document.id)})
        count = await db.scalar(
            select(func.count())
            .select_from(DocumentChunk)
            .where(DocumentChunk.document_id == document.id)
        )

    assert fake.batch_sizes == []
    assert count == 0


@pytest.mark.asyncio
async def test_batching_respects_configured_limit(
    db: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, document = await _document(db, "batching")
    configured = settings.model_copy(update={"AI_EMBED_BATCH": 2})
    fake = SpyEmbedder()
    _patch_inputs(
        monkeypatch,
        fake,
        [Page(number=1, text="Supplier pricing details and delivery terms. " * 400, words=[])],
        configured,
    )

    async with with_tenant(db, tenant.id):
        await embed_document(db, {"document_id": str(document.id)})

    assert len(fake.batch_sizes) > 1
    assert all(size <= 2 for size in fake.batch_sizes)


def test_dims_mismatch_fails_startup(settings: Settings) -> None:
    with pytest.raises(ValidationError, match="AI_EMBED_DIMS"):
        Settings.model_validate(settings.model_dump() | {"AI_EMBED_DIMS": 768})


COVERS: list[str] = []
