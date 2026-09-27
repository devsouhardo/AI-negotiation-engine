"""Hybrid vector and keyword retrieval over tenant-scoped document chunks."""

from collections.abc import Callable
from uuid import UUID, uuid4

import httpx
import pytest
from app.ai.embeddings import EmbeddingTask, FakeEmbedder
from app.db.tenant import with_tenant
from app.models.document import Document, DocumentChunk, DocumentKind, DocumentStatus
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.services import retrieval
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs


class SpyFakeEmbedder(FakeEmbedder):
    """The deterministic fake plus proof that retrieval uses the query task."""

    def __init__(self) -> None:
        super().__init__(dimensions=1024)
        self.tasks: list[EmbeddingTask] = []

    async def embed(self, texts: list[str], task: EmbeddingTask) -> list[list[float]]:
        self.tasks.append(task)
        return await super().embed(texts, task)


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Retrieval {label} {suffix}",
        auth_org_id=f"retrieval-{label}-{suffix}",
        slug=f"retrieval-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


async def _supplier(db: AsyncSession, tenant_id: UUID, label: str) -> Supplier:
    async with with_tenant(db, tenant_id):
        supplier = Supplier.new(
            tenant_id=tenant_id,
            name=f"{label} Supplier",
            normalized_name=f"{label.lower()}-supplier",
        )
        db.add(supplier)
        await db.flush()
        return supplier


async def _query_vector(query: str) -> list[float]:
    return (await FakeEmbedder(dimensions=1024).embed([query], "RETRIEVAL_QUERY"))[0]


async def _chunk(  # noqa: PLR0913 -- each argument is a distinct retrieval fact
    db: AsyncSession,
    tenant_id: UUID,
    *,
    text: str,
    embedding: list[float] | None,
    kind: DocumentKind = DocumentKind.OTHER,
    status: DocumentStatus = DocumentStatus.EXTRACTED,
    supplier_id: UUID | None = None,
) -> DocumentChunk:
    async with with_tenant(db, tenant_id):
        document = Document.new(
            tenant_id=tenant_id,
            storage_key=f"retrieval/{uuid4()}",
            filename=f"{uuid4().hex}.pdf",
            mime="application/pdf",
            sha256=uuid4().hex * 2,
            kind=kind,
            status=status,
            supplier_id=supplier_id,
        )
        db.add(document)
        await db.flush()
        chunk = DocumentChunk(
            tenant_id=tenant_id,
            document_id=document.id,
            page=1,
            ordinal=0,
            char_start=0,
            char_end=len(text),
            text=text,
            embedding=embedding,
        )
        db.add(chunk)
        await db.flush()
        return chunk


async def test_vector_hit_ranks_semantically_similar_chunk_first(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "vector")
    query = "renewable carton supply"
    query_vector = await _query_vector(query)
    similar = await _chunk(
        db,
        tenant.id,
        text="Plant-fibre packaging agreement",
        embedding=query_vector,
    )
    await _chunk(
        db,
        tenant.id,
        text="Unrelated logistics notes",
        embedding=[-value for value in query_vector],
    )
    embedder = SpyFakeEmbedder()
    monkeypatch.setattr(retrieval, "_embedder", lambda session: embedder)

    with capture_logs() as logs:
        async with with_tenant(db, tenant.id) as scoped:
            hits = await retrieval.search(scoped, query)

    assert hits[0].chunk_id == similar.id
    assert embedder.tasks == ["RETRIEVAL_QUERY"]
    assert logs[-1]["event"] == "retrieval.search"
    assert logs[-1]["k"] == 8
    assert logs[-1]["filters"] == []
    assert "latency_ms" in logs[-1]
    assert query not in repr(logs)


async def test_keyword_hit_found_without_vector_match(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "keyword")
    chunk = await _chunk(
        db,
        tenant.id,
        text="Emergency nitrile glove restock details",
        embedding=None,
    )
    monkeypatch.setattr(retrieval, "_embedder", lambda session: SpyFakeEmbedder())

    async with with_tenant(db, tenant.id) as scoped:
        hits = await retrieval.search(scoped, "emergency nitrile glove")

    assert [hit.chunk_id for hit in hits] == [chunk.id]


async def test_rrf_merges_and_dedupes(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    tenant = await _tenant(db, "rrf")
    query = "hybrid procurement"
    query_vector = await _query_vector(query)
    overlap = await _chunk(
        db,
        tenant.id,
        text="Hybrid procurement reference",
        embedding=query_vector,
    )
    vector_only = await _chunk(
        db,
        tenant.id,
        text="Semantically aligned but lexically different",
        embedding=query_vector,
    )
    keyword_only = await _chunk(
        db,
        tenant.id,
        text="Hybrid procurement appendix",
        embedding=None,
    )
    monkeypatch.setattr(retrieval, "_embedder", lambda session: SpyFakeEmbedder())

    async with with_tenant(db, tenant.id) as scoped:
        hits = await retrieval.search(scoped, query)

    assert hits[0].chunk_id == overlap.id
    assert {hit.chunk_id for hit in hits} == {overlap.id, vector_only.id, keyword_only.id}
    assert [hit.chunk_id for hit in hits].count(overlap.id) == 1


async def test_filters_supplier_and_kind(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    tenant = await _tenant(db, "filters")
    apex = await _supplier(db, tenant.id, "Apex")
    meridian = await _supplier(db, tenant.id, "Meridian")
    query = "price schedule"
    query_vector = await _query_vector(query)
    expected = await _chunk(
        db,
        tenant.id,
        text="Apex price schedule",
        embedding=query_vector,
        kind=DocumentKind.QUOTE,
        supplier_id=apex.id,
    )
    await _chunk(
        db,
        tenant.id,
        text="Apex price schedule contract",
        embedding=query_vector,
        kind=DocumentKind.CONTRACT,
        supplier_id=apex.id,
    )
    await _chunk(
        db,
        tenant.id,
        text="Meridian price schedule",
        embedding=query_vector,
        kind=DocumentKind.QUOTE,
        supplier_id=meridian.id,
    )
    monkeypatch.setattr(retrieval, "_embedder", lambda session: SpyFakeEmbedder())

    async with with_tenant(db, tenant.id) as scoped:
        hits = await retrieval.search(
            scoped,
            query,
            supplier_id=apex.id,
            kind=DocumentKind.QUOTE,
        )

    assert [hit.chunk_id for hit in hits] == [expected.id]
    assert hits[0].document.kind == DocumentKind.QUOTE
    assert hits[0].document.supplier_id == apex.id


async def test_quarantined_excluded(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    tenant = await _tenant(db, "quarantine")
    query = "sensitive supplier terms"
    query_vector = await _query_vector(query)
    visible = await _chunk(
        db,
        tenant.id,
        text="Sensitive supplier terms approved",
        embedding=query_vector,
    )
    quarantined = await _chunk(
        db,
        tenant.id,
        text="Sensitive supplier terms quarantined",
        embedding=query_vector,
        status=DocumentStatus.QUARANTINED,
    )
    monkeypatch.setattr(retrieval, "_embedder", lambda session: SpyFakeEmbedder())

    async with with_tenant(db, tenant.id) as scoped:
        hits = await retrieval.search(scoped, query)

    assert visible.id in {hit.chunk_id for hit in hits}
    assert quarantined.id not in {hit.chunk_id for hit in hits}


async def test_empty_query_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "empty")

    response = await client.get(
        "/search",
        params={"q": ""},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["type"] == "validation_error"


COVERS = ["GET /search"]
