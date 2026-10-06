"""Document pipeline ordering, idempotency, review routing, and status API."""

import hashlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from app.ai.chunking import Chunk
from app.ai.classify_document import Classification
from app.db.tenant import with_tenant
from app.integrations.pdf import Page
from app.jobs.classify_document import classify_document
from app.jobs.embed_document import embed_document
from app.jobs.extract_document import extract_document
from app.jobs.parse_document import parse_document
from app.jobs.pipeline import (
    next_stage,
    start_pipeline,
    verify_sender_job,
)
from app.jobs.worker import Worker
from app.models.document import (
    Document,
    DocumentChunk,
    DocumentKind,
    DocumentSource,
    DocumentStatus,
)
from app.models.job import Job
from app.models.review import ReviewItem
from app.models.tenant import Tenant
from app.schemas.quote_extraction import QuoteExtraction
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

FIXTURES = Path(__file__).parents[1] / "fixtures" / "pdf"


class MemoryStorage:
    """Small in-memory storage implementing the PDF reader contract."""

    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects

    def open_stream(self, key: str) -> Iterator[bytes]:
        yield self.objects[key]


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Pipeline {label} {suffix}",
        auth_org_id=f"pipeline-{label}-{suffix}",
        slug=f"pipeline-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


def _document(  # noqa: PLR0913 -- options vary across stage-focused document fixtures
    tenant_id: UUID,
    *,
    fixture_name: str = "quote_meridian.pdf",
    source: DocumentSource = DocumentSource.UPLOAD,
    kind: DocumentKind = DocumentKind.UNKNOWN,
    status: DocumentStatus = DocumentStatus.RECEIVED,
    mime: str = "application/pdf",
    parent_document_id: UUID | None = None,
    meta: dict[str, object] | None = None,
) -> Document:
    data = (FIXTURES / fixture_name).read_bytes()
    return Document.new(
        tenant_id=tenant_id,
        storage_key=f"tenants/{tenant_id}/documents/{uuid4()}/{fixture_name}",
        filename=fixture_name,
        mime=mime,
        size=len(data),
        sha256=hashlib.sha256(data + tenant_id.bytes + uuid4().bytes).hexdigest(),
        source=source,
        kind=kind,
        status=status,
        parent_document_id=parent_document_id,
        meta={} if meta is None else meta,
    )


async def _job_for(db: AsyncSession, document_id: UUID, name: str) -> Job:
    result = await db.scalar(
        select(Job)
        .where(Job.name == name, Job.payload["document_id"].astext == str(document_id))
        .order_by(Job.created_at.desc())
    )
    assert result is not None
    return result


@pytest.mark.gate
@pytest.mark.asyncio
async def test_upload_pdf_quote_runs_parse_classify_embed_extract_in_order(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "quote-chain")
    raw = (FIXTURES / "quote_meridian.pdf").read_bytes()
    document = _document(tenant.id)
    storage = MemoryStorage({document.storage_key: raw})
    monkeypatch.setattr("app.jobs.parse_document._storage", lambda: storage)

    async def page_one(_document: Document) -> str:
        return "Meridian Supply quotation"

    monkeypatch.setattr("app.jobs.classify_document._page_one_text", page_one)
    monkeypatch.setattr(
        "app.jobs.classify_document.precheck",
        lambda _document, _text: Classification(
            kind="quote",
            confidence=0.99,
            supplier_name_guess="Meridian Supply",
            signals=["test cassette"],
        ),
    )

    async def pages(_document: Document) -> list[Page]:
        return [Page(number=1, text="Meridian Supply quotation. " * 100, words=[])]

    async def vectors(
        _session: AsyncSession,
        _document: Document,
        missing: list[Chunk],
        _settings: object,
    ) -> dict[int, list[float]]:
        return {chunk.ordinal: [0.0] * 1024 for chunk in missing}

    monkeypatch.setattr("app.jobs.embed_document.pages_for_document", pages)
    monkeypatch.setattr("app.jobs.embed_document._embed_missing", vectors)

    class _NoLines:
        async def complete_structured(self, **kwargs: object) -> object:
            del kwargs
            value = QuoteExtraction(supplier_name="Meridian Supply", lines=[])
            return type("Result", (), {"value": value})()

    monkeypatch.setattr("app.jobs.extract_document._provider", lambda session: _NoLines())

    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
        await start_pipeline(db, document)

        await parse_document(db, {"document_id": str(document.id)})
        assert (await _job_for(db, document.id, "classify_document")).status == "queued"

        await classify_document(db, {"document_id": str(document.id)})
        assert (await _job_for(db, document.id, "embed_document")).status == "queued"

        await embed_document(db, {"document_id": str(document.id)})
        assert (await _job_for(db, document.id, "extract_document")).status == "queued"

        await extract_document(db, {"document_id": str(document.id)})
        await db.refresh(document)
        chunks = list(
            (
                await db.scalars(
                    select(DocumentChunk).where(DocumentChunk.document_id == document.id)
                )
            ).all()
        )
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == document.id))

    assert [
        (await _job_for(db, document.id, name)).name
        for name in ("parse_document", "classify_document", "embed_document", "extract_document")
    ] == ["parse_document", "classify_document", "embed_document", "extract_document"]
    assert chunks
    assert document.kind == DocumentKind.QUOTE.value
    assert document.status == DocumentStatus.REVIEW.value
    assert review is not None
    assert review.reason == "no_lines"
    pipeline = cast("dict[str, object]", document.meta["pipeline"])
    assert {
        stage: cast("dict[str, object]", pipeline[stage])["status"]
        for stage in ("parse", "classify", "embed")
    } == {stage: "completed" for stage in ("parse", "classify", "embed")}
    assert cast("dict[str, object]", pipeline["extract"])["status"] == "review"


@pytest.mark.asyncio
async def test_email_document_runs_sender_check_before_classify(db: AsyncSession) -> None:
    tenant = await _tenant(db, "email-order")
    document = _document(
        tenant.id,
        fixture_name="quote_meridian.pdf",
        source=DocumentSource.EMAIL,
        kind=DocumentKind.EMAIL,
        mime="message/rfc822",
        meta={
            "original_from": {"display_name": "Buyer", "address": "buyer@example.test"},
            "headers_authenticated": True,
        },
    )

    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
        document.status = DocumentStatus.PARSED.value
        assert next_stage(document) == "verify_sender"
        await verify_sender_job(db, {"document_id": str(document.id)})
        classify_job = await _job_for(db, document.id, "classify_document")

    assert classify_job.status == "queued"
    pipeline = cast("dict[str, object]", document.meta["pipeline"])
    sender = cast("dict[str, object]", pipeline["sender_check"])
    assert sender["status"] == "completed"


@pytest.mark.asyncio
async def test_quarantined_stops_pipeline(db: AsyncSession) -> None:
    tenant = await _tenant(db, "quarantined")
    document = _document(
        tenant.id,
        source=DocumentSource.EMAIL,
        status=DocumentStatus.QUARANTINED,
    )
    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
        assert next_stage(document) is None


@pytest.mark.asyncio
async def test_attachment_children_get_own_pipeline(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "attachment")
    parent = _document(
        tenant.id,
        source=DocumentSource.EMAIL,
        kind=DocumentKind.EMAIL,
        status=DocumentStatus.CLASSIFIED,
        mime="message/rfc822",
    )
    async with with_tenant(db, tenant.id):
        db.add(parent)
        await db.flush()
        child = _document(
            tenant.id,
            source=DocumentSource.EMAIL,
            parent_document_id=parent.id,
        )
        raw = (FIXTURES / "quote_meridian.pdf").read_bytes()
        monkeypatch.setattr(
            "app.jobs.parse_document._storage",
            lambda: MemoryStorage({child.storage_key: raw}),
        )
        db.add(child)
        await db.flush()
        assert next_stage(parent) is None
        await start_pipeline(db, child)
        await parse_document(db, {"document_id": str(child.id)})
        classify_job = await _job_for(db, child.id, "classify_document")
        child_pipeline = cast("dict[str, object]", child.meta["pipeline"])

    assert classify_job.payload["document_id"] == str(child.id)
    assert cast("dict[str, object]", child_pipeline["parse"])["status"] == "completed"
    assert parent.kind == DocumentKind.EMAIL.value
    assert parent.status == DocumentStatus.CLASSIFIED.value


@pytest.mark.asyncio
async def test_start_pipeline_idempotent_without_force(db: AsyncSession) -> None:
    tenant = await _tenant(db, "idempotent")
    document = _document(tenant.id)

    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
        first = await start_pipeline(db, document)
        repeated = await start_pipeline(db, document)
        forced = await start_pipeline(db, document, force=True)
        jobs = list(
            (
                await db.scalars(
                    select(Job).where(Job.name == "parse_document").order_by(Job.created_at)
                )
            ).all()
        )

    assert first is not None
    assert repeated is None
    assert forced is not None
    assert len(jobs) == 2
    assert all(job.idempotency_key.startswith(f"parse:{document.id}:") for job in jobs)
    assert jobs[0].idempotency_key != jobs[1].idempotency_key


@pytest.mark.asyncio
async def test_dead_stage_routes_to_review_with_reason(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "dead-stage")
    document = _document(tenant.id, status=DocumentStatus.CLASSIFIED, kind=DocumentKind.QUOTE)
    job: Job

    async def broken_handler(_session: AsyncSession, _payload: dict[str, object]) -> None:
        raise RuntimeError("provider timeout")

    monkeypatch.setattr("app.jobs.worker.handlers", lambda: {"embed_document": broken_handler})

    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
        tenant_id = tenant.id
        document_id = document.id
        job = Job.new(
            name="embed_document",
            payload={"document_id": str(document_id)},
            idempotency_key=f"embed:{document_id}:{document.sha256}",
            tenant_id=tenant_id,
        )
        job.status = "running"
        job.attempts = 5
        db.add(job)
        await db.flush()
    await Worker().process_job(db, job)

    async with with_tenant(db, tenant_id):
        loaded_document = await db.get(Document, document_id)
        assert loaded_document is not None
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == document_id))

    assert job.status == "dead"
    assert loaded_document.status == DocumentStatus.REVIEW.value
    assert review is not None
    assert review.kind == "low_confidence_extraction"
    assert review.reason == "stage_dead:embed"
    pipeline = cast("dict[str, object]", loaded_document.meta["pipeline"])
    stage = cast("dict[str, object]", pipeline["embed"])
    assert stage["status"] == "dead"
    assert stage["error"] == "provider timeout"


@pytest.mark.asyncio
async def test_pipeline_endpoint_reports_stage_status(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "endpoint")
    document = _document(
        tenant.id,
        meta={
            "pipeline": {
                "parse": {
                    "status": "completed",
                    "started_at": "2026-09-23T00:00:00+00:00",
                    "finished_at": "2026-09-23T00:00:01+00:00",
                    "error": None,
                }
            }
        },
    )
    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()

    response = await client.get(
        f"/documents/{document.id}/pipeline",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["document_id"] == str(document.id)
    assert body["pipeline"]["parse"]["status"] == "completed"


COVERS = [
    "GET /documents/{document_id}/pipeline",
]


@pytest.mark.parametrize(
    ("mime", "expected"),
    [("text/csv", None), ("application/pdf", "embed_document")],
    ids=["csv", "pdf"],
)
def test_tabular_document_stops_after_classify(mime: str, expected: str | None) -> None:
    """A CSV goes on through the mapping screen and import_tabular, not embed and extract (#597)."""

    document = Document(
        mime=mime,
        source=DocumentSource.UPLOAD.value,
        kind=DocumentKind.PO.value,
        status=DocumentStatus.CLASSIFIED.value,
        meta={},
    )

    assert next_stage(document) == expected
