"""The parse_document job persists PDF outcomes and review routing."""

import hashlib
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from app.db.tenant import with_tenant
from app.jobs.parse_document import parse_document
from app.models.document import Document, DocumentStatus
from app.models.review import ReviewItem
from app.models.tenant import Tenant
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

FIXTURES = Path(__file__).parents[1] / "fixtures" / "pdf"


class MemoryStorage:
    """Small storage stand-in exposing the production streaming contract."""

    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects

    def open_stream(self, key: str) -> Iterator[bytes]:
        yield self.objects[key]


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"PDF parse {label} {suffix}",
        auth_org_id=f"pdf-parse-{label}-{suffix}",
        slug=f"pdf-parse-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


async def _document(
    db: AsyncSession,
    tenant: Tenant,
    fixture_name: str,
) -> tuple[Document, MemoryStorage]:
    data = (FIXTURES / fixture_name).read_bytes()
    key = f"t/{tenant.id}/doc/{uuid4()}/{fixture_name}"
    document = Document.new(
        tenant_id=tenant.id,
        storage_key=key,
        filename=fixture_name,
        mime="application/pdf",
        size=len(data),
        sha256=hashlib.sha256(data + tenant.id.bytes).hexdigest(),
        meta={},
    )
    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
    return document, MemoryStorage({key: data})


@pytest.mark.asyncio
async def test_job_sets_parsed_and_meta(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    tenant = await _tenant(db, "parsed")
    document, storage = await _document(db, tenant, "contract_apex.pdf")
    monkeypatch.setattr("app.jobs.parse_document._storage", lambda: storage)

    async with with_tenant(db, tenant.id):
        await parse_document(db, {"document_id": str(document.id)})
        await db.refresh(document)

    assert document.status == DocumentStatus.PARSED.value
    assert document.meta["page_count"] == 12
    assert document.meta["has_text_layer"] is True
    assert "text" not in document.meta


@pytest.mark.asyncio
async def test_scanned_routes_to_review_with_reason(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "scanned")
    document, storage = await _document(db, tenant, "scanned_quote.pdf")
    monkeypatch.setattr("app.jobs.parse_document._storage", lambda: storage)

    async with with_tenant(db, tenant.id):
        await parse_document(db, {"document_id": str(document.id)})
        await db.refresh(document)
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == document.id))

    assert document.status == DocumentStatus.REVIEW.value
    assert document.meta["page_count"] == 1
    assert document.meta["has_text_layer"] is False
    assert review is not None
    assert review.kind == "low_confidence_extraction"
    assert review.reason == "no_text_layer"


@pytest.mark.asyncio
async def test_job_idempotent_on_rerun(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    tenant = await _tenant(db, "idempotent")
    document, storage = await _document(db, tenant, "scanned_quote.pdf")
    monkeypatch.setattr("app.jobs.parse_document._storage", lambda: storage)

    async with with_tenant(db, tenant.id):
        await parse_document(db, {"document_id": str(document.id)})
        await parse_document(db, {"document_id": str(document.id)})
        review_count = await db.scalar(
            select(func.count()).select_from(ReviewItem).where(ReviewItem.subject_id == document.id)
        )

    assert review_count == 1


COVERS: list[str] = []
