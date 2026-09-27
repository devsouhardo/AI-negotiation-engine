"""Pooled-connection RLS proof for hybrid document-chunk retrieval."""

from uuid import UUID, uuid4

import pytest
from app.ai.embeddings import FakeEmbedder
from app.config import Settings
from app.db.tenant import with_tenant
from app.models.document import Document, DocumentChunk, DocumentKind, DocumentStatus
from app.services import retrieval
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.rls.conftest import SET_PROBE_ROLE, TenantPair
from tests.rls.probe import admin_connection

_ITERATIONS = 20


async def _query_vector(query: str) -> list[float]:
    return (await FakeEmbedder(dimensions=1024).embed([query], "RETRIEVAL_QUERY"))[0]


async def _seed_chunk(
    engine: AsyncEngine,
    tenant_id: UUID,
    *,
    query: str,
    embedding: list[float],
) -> DocumentChunk:
    async with (
        AsyncSession(bind=engine, expire_on_commit=False) as session,
        with_tenant(session, tenant_id) as scoped,
    ):
        document = Document.new(
            tenant_id=tenant_id,
            storage_key=f"retrieval-rls/{uuid4()}",
            filename=f"{uuid4().hex}.pdf",
            mime="application/pdf",
            sha256=uuid4().hex * 2,
            kind=DocumentKind.OTHER,
            status=DocumentStatus.EXTRACTED,
        )
        scoped.add(document)
        await scoped.flush()
        chunk = DocumentChunk(
            tenant_id=tenant_id,
            document_id=document.id,
            page=1,
            ordinal=0,
            char_start=0,
            char_end=len(query),
            text=f"{query} tenant {tenant_id}",
            embedding=embedding,
        )
        scoped.add(chunk)
        await scoped.flush()
        await scoped.commit()
        return chunk


async def _delete_documents(database_url: str, tenant_ids: tuple[UUID, ...]) -> None:
    connection = await admin_connection(database_url)
    try:
        await connection.execute(
            "DELETE FROM document WHERE tenant_id = ANY($1::uuid[])", list(tenant_ids)
        )
    finally:
        await connection.close()


@pytest.mark.gate
async def test_identical_embedding_in_other_tenant_never_returned(  # noqa: PLR0913, PLR0917
    direct_engine: AsyncEngine,
    pooled_engine: AsyncEngine,
    two_tenants: TenantPair,
    settings: Settings,
    direct_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    query = "identical private supplier context"
    embedding = await _query_vector(query)
    chunk_a = await _seed_chunk(
        direct_engine,
        two_tenants.tenant_a,
        query=query,
        embedding=embedding,
    )
    chunk_b = await _seed_chunk(
        direct_engine,
        two_tenants.tenant_b,
        query=query,
        embedding=embedding,
    )
    fake = FakeEmbedder(dimensions=1024)
    monkeypatch.setattr(retrieval, "_embedder", lambda session: fake)

    try:
        for _ in range(_ITERATIONS):
            async with (
                AsyncSession(bind=pooled_engine, expire_on_commit=False) as session,
                with_tenant(session, two_tenants.tenant_a) as scoped,
            ):
                await scoped.execute(SET_PROBE_ROLE)
                hits = await retrieval.search(scoped, query)

            assert chunk_a.id in {hit.chunk_id for hit in hits}
            assert chunk_b.id not in {hit.chunk_id for hit in hits}
            assert all(hit.document_id != chunk_b.document_id for hit in hits)
    finally:
        admin_url = str(settings.DATABASE_URL_TEST_MIGRATE or direct_database_url)
        await _delete_documents(
            admin_url,
            (two_tenants.tenant_a, two_tenants.tenant_b),
        )
