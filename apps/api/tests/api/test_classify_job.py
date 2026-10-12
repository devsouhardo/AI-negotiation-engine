"""Database behavior of the document classification job."""

from typing import Literal
from uuid import uuid4

import pytest
from app.ai.classify_document import Classification
from app.ai.errors import ModelRefused
from app.db.tenant import with_tenant
from app.jobs.classify_document import classify_document
from app.models.document import Document, DocumentKind, DocumentStatus
from app.models.review import ReviewItem
from app.models.tenant import Tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class _FakeProvider:
    def __init__(self, classification: Classification | None = None) -> None:
        self.classification = classification
        self.calls = 0

    async def complete_structured(self, **kwargs: object) -> object:
        del kwargs
        self.calls += 1
        if self.classification is None:
            raise ModelRefused("model refused response: SAFETY")
        return type("Result", (), {"value": self.classification})()


async def _document(
    db: AsyncSession,
    label: str,
    *,
    filename: str = "message.eml",
    user_kind: DocumentKind | None = None,
) -> tuple[Tenant, Document]:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(f"Classification {label} {suffix}", f"classification-{label}-{suffix}")
    db.add(tenant)
    await db.flush()
    await db.commit()
    document = Document.new(
        tenant_id=tenant.id,
        storage_key=f"tenants/{tenant.id}/{filename}",
        filename=filename,
        mime="message/rfc822",
        size=100,
        sha256=uuid4().hex,
        source="email",
        kind=(user_kind or DocumentKind.UNKNOWN).value,
        status=DocumentStatus.PARSED.value,
        meta={
            "text": "Hi, please confirm next week's delivery.",
            **({} if user_kind is None else {"kind_source": "user"}),
        },
    )
    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
    return tenant, document


def _classification(
    kind: Literal["quote", "invoice", "contract", "po", "email", "other"] = "quote",
    confidence: float = 0.99,
    supplier_name_guess: str | None = "Meridian Supply",
) -> Classification:
    return Classification(
        kind=kind,
        confidence=confidence,
        supplier_name_guess=supplier_name_guess,
        signals=["quotation language"],
    )


def _classification_meta(document: Document) -> dict[str, object]:
    value = document.meta.get("classification")
    assert isinstance(value, dict)
    return value


def _patch_provider(monkeypatch: pytest.MonkeyPatch, provider: _FakeProvider) -> None:
    monkeypatch.setattr("app.jobs.classify_document._provider", lambda session: provider)


@pytest.mark.asyncio
async def test_filename_precheck_skips_model(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, document = await _document(db, "filename", filename="invoice_2026_1842.pdf")
    provider = _FakeProvider()
    _patch_provider(monkeypatch, provider)

    async with with_tenant(db, tenant.id):
        await classify_document(db, {"document_id": str(document.id)})
        await db.refresh(document)

    assert provider.calls == 0
    assert document.kind == DocumentKind.INVOICE.value
    assert document.status == DocumentStatus.CLASSIFIED.value
    assert _classification_meta(document)["signals"] == ["filename"]


@pytest.mark.asyncio
async def test_low_confidence_routes_to_review(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, document = await _document(db, "low-confidence")
    provider = _FakeProvider(_classification(confidence=0.7))
    _patch_provider(monkeypatch, provider)

    async with with_tenant(db, tenant.id):
        await classify_document(db, {"document_id": str(document.id)})
        await db.refresh(document)
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == document.id))

    assert document.kind == DocumentKind.QUOTE.value
    assert document.status == DocumentStatus.REVIEW.value
    assert review is not None
    assert review.kind == "low_confidence_extraction"
    assert review.reason == "classification_confidence"


@pytest.mark.asyncio
async def test_sets_kind_and_status_classified(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, document = await _document(db, "classified")
    _patch_provider(monkeypatch, _FakeProvider(_classification()))

    async with with_tenant(db, tenant.id):
        await classify_document(db, {"document_id": str(document.id)})
        await db.refresh(document)

    assert document.kind == DocumentKind.QUOTE.value
    assert document.status == DocumentStatus.CLASSIFIED.value
    assert _classification_meta(document)["confidence"] == 0.99


@pytest.mark.asyncio
async def test_guess_never_sets_supplier_id(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, document = await _document(db, "supplier-guess")
    _patch_provider(monkeypatch, _FakeProvider(_classification()))

    async with with_tenant(db, tenant.id):
        await classify_document(db, {"document_id": str(document.id)})
        await db.refresh(document)

    assert _classification_meta(document)["supplier_name_guess"] == "Meridian Supply"
    assert document.supplier_id is None


@pytest.mark.asyncio
async def test_refusal_routes_to_review(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    tenant, document = await _document(db, "refusal")
    provider = _FakeProvider()
    _patch_provider(monkeypatch, provider)

    async with with_tenant(db, tenant.id):
        await classify_document(db, {"document_id": str(document.id)})
        await db.refresh(document)
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == document.id))

    assert provider.calls == 1
    assert document.status == DocumentStatus.REVIEW.value
    assert review is not None
    assert review.kind == "low_confidence_extraction"
    assert review.reason == "classification_confidence"


__all__: list[str] = []

COVERS: list[str] = []


@pytest.mark.asyncio
async def test_second_classify_run_is_a_no_op(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A duplicate classify run neither calls the model nor opens a second review item (#595)."""

    tenant, document = await _document(db, "second-run")
    provider = _FakeProvider(_classification(confidence=0.7))
    _patch_provider(monkeypatch, provider)
    async with with_tenant(db, tenant.id):
        await classify_document(db, {"document_id": str(document.id)})
        await classify_document(db, {"document_id": str(document.id)})
        reviews = (
            await db.scalars(select(ReviewItem).where(ReviewItem.subject_id == document.id))
        ).all()

    assert provider.calls == 1
    assert len(reviews) == 1


async def _classify_user_kind(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, label: str, provider: _FakeProvider
) -> tuple[Document, ReviewItem | None]:
    tenant, document = await _document(db, label, user_kind=DocumentKind.QUOTE)
    _patch_provider(monkeypatch, provider)
    async with with_tenant(db, tenant.id):
        await classify_document(db, {"document_id": str(document.id)})
        await db.refresh(document)
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == document.id))
    return document, review


@pytest.mark.asyncio
async def test_user_kind_survives_a_confident_disagreement(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A kind the buyer chose wins; the classifier's view is kept as a note (#772)."""

    document, review = await _classify_user_kind(
        db, monkeypatch, "user-disagree", _FakeProvider(_classification(kind="invoice"))
    )

    assert document.kind == DocumentKind.QUOTE.value
    assert document.status == DocumentStatus.CLASSIFIED.value
    assert _classification_meta(document)["kind"] == "invoice"
    assert _classification_meta(document)["disagrees_with_user"] is True
    assert review is None


@pytest.mark.asyncio
async def test_user_kind_skips_the_low_confidence_review(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    document, review = await _classify_user_kind(
        db, monkeypatch, "user-low", _FakeProvider(_classification(kind="invoice", confidence=0.5))
    )

    assert document.kind == DocumentKind.QUOTE.value
    assert document.status == DocumentStatus.CLASSIFIED.value
    assert _classification_meta(document)["disagrees_with_user"] is False
    assert review is None


@pytest.mark.asyncio
async def test_user_kind_survives_a_refusal(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    document, review = await _classify_user_kind(db, monkeypatch, "user-refusal", _FakeProvider())

    assert document.kind == DocumentKind.QUOTE.value
    assert document.status == DocumentStatus.CLASSIFIED.value
    assert review is None
