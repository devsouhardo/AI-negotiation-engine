"""Classify parsed documents and route uncertain outcomes to human review."""

from collections.abc import Iterator
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.ai.classify_document import (
    Classification,
    classify,
    precheck,
    sender_domain_for_document,
)
from app.ai.errors import ModelRefused
from app.ai.provider import Provider
from app.config import get_settings
from app.integrations.pdf import extract as extract_pdf
from app.integrations.storage import Storage, get_storage
from app.jobs.pipeline import begin_pipeline_stage, finish_pipeline_stage
from app.jobs.registry import job
from app.logging import get_logger
from app.models.document import Document, DocumentStatus, set_status_and_audit
from app.models.review import ReviewKind
from app.rules.injection_scan import scan
from app.services.review import route_to_review

_CONFIDENCE_THRESHOLD = 0.8


class _HasOpenStream(Protocol):
    def open_stream(self, key: str) -> Iterator[bytes]: ...


def _storage() -> Storage:
    """Build production storage behind a testable seam."""

    return get_storage(get_settings())


def _read_bytes(storage: _HasOpenStream, key: str) -> bytes:
    return b"".join(storage.open_stream(key))


def _provider(session: AsyncSession) -> Provider:
    """Build the provider used by this job's model call; a test seam."""

    return Provider(session=session)


async def _page_one_text(document: Document) -> str:
    """Load page one or the parsed email body; classify only its first 3,000 chars."""

    parsed_text = document.meta.get("text")
    if isinstance(parsed_text, str) and document.mime != "application/pdf":
        return parsed_text[:3000]
    if document.mime == "application/pdf":
        data = await run_in_threadpool(_read_bytes, _storage(), document.storage_key)
        result = await run_in_threadpool(extract_pdf, data)
        if result.pages:
            return result.pages[0].text[:3000]
    return ""


async def _sender_domain(session: AsyncSession, document: Document) -> str | None:
    """Use the parsed email sender metadata for an email or its attachment."""

    sender_domain = sender_domain_for_document(document)
    if sender_domain is not None or document.parent_document_id is None:
        return sender_domain
    parent = await session.get(Document, document.parent_document_id)
    return sender_domain_for_document(parent) if parent is not None else None


async def _route_classification_review(
    session: AsyncSession,
    document: Document,
    *,
    signals: list[str] | None = None,
    confidence: float | None = None,
) -> None:
    if confidence is not None and signals is not None:
        document.meta = {
            **document.meta,
            "classification": {"confidence": confidence, "signals": signals},
        }
    await set_status_and_audit(
        session,
        document,
        DocumentStatus.REVIEW,
        "classification_confidence",
    )
    await route_to_review(
        session,
        kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
        subject_type="document",
        subject_id=document.id,
        reason="classification_confidence",
    )


def _user_kind(document: Document) -> str | None:
    """The kind a buyer chose at upload, which the classifier never overrides (#772)."""

    return document.kind if document.meta.get("kind_source") == "user" else None


def _store_classification(document: Document, result: Classification) -> None:
    user_kind = _user_kind(document)
    if user_kind is not None:
        # Keep the buyer's kind; a confident disagreement is a note on the document, not a review.
        disagrees = result.kind != user_kind and result.confidence >= _CONFIDENCE_THRESHOLD
        document.meta = {
            **document.meta,
            "classification": {
                "confidence": result.confidence,
                "signals": result.signals,
                "supplier_name_guess": result.supplier_name_guess,
                "kind": result.kind,
                "disagrees_with_user": disagrees,
            },
        }
        return
    document.kind = result.kind
    document.meta = {
        **document.meta,
        "classification": {
            "confidence": result.confidence,
            "signals": result.signals,
            "supplier_name_guess": result.supplier_name_guess,
        },
    }


async def _flag_injection_signals(session: AsyncSession, document: Document, text: str) -> None:
    """Advisory-only: never gates classification, never blocks extraction (#224)."""

    signals = scan(text)
    document.meta = {
        **document.meta,
        "injection_signals": [
            {"category": signal.category, "pattern": signal.pattern, "excerpt": signal.excerpt}
            for signal in signals
        ],
    }
    if signals:
        await route_to_review(
            session,
            kind=ReviewKind.OTHER.value,
            subject_type="document",
            subject_id=document.id,
            reason="instruction_like_content",
        )


async def _classify_document(
    session: AsyncSession,
    document: Document,
    text: str,
    sender_domain: str | None,
    *,
    case: str | None = None,
) -> None:
    deterministic = precheck(document, text)
    if deterministic is not None:
        result = deterministic
    else:
        try:
            result = await classify(
                _provider(session),
                document,
                text,
                sender_domain=sender_domain,
                case=case,
            )
        except ModelRefused:
            if _user_kind(document) is not None:
                await _flag_injection_signals(session, document, text)
                await set_status_and_audit(session, document, DocumentStatus.CLASSIFIED)
                return
            await _route_classification_review(
                session,
                document,
                confidence=0.0,
                signals=["model_refused"],
            )
            return

    _store_classification(document, result)
    await _flag_injection_signals(session, document, text)
    if result.confidence < _CONFIDENCE_THRESHOLD and _user_kind(document) is None:
        await _route_classification_review(session, document)
        return
    await set_status_and_audit(session, document, DocumentStatus.CLASSIFIED)


@job("classify_document")
async def classify_document(session: AsyncSession, payload: dict[str, object]) -> None:
    """Classify one parsed document; already handled documents are idempotent no-ops."""

    raw_id = payload.get("document_id")
    if not isinstance(raw_id, str):
        get_logger().error("classify_document payload has no document_id")
        return
    try:
        document_id = UUID(raw_id)
    except ValueError:
        get_logger().error("classify_document payload has invalid document_id", document_id=raw_id)
        return

    # Locked, so a duplicate run waits and then sees the document past parsed.
    document = await session.scalar(
        select(Document).where(Document.id == document_id).with_for_update()
    )
    if document is None:
        get_logger().info("classify_document skipped; document is gone", document_id=raw_id)
        return
    if document.status != DocumentStatus.PARSED.value:
        get_logger().info(
            "classify_document skipped; document is not parsed",
            document_id=raw_id,
            status=document.status,
        )
        return
    if not begin_pipeline_stage(document, "classify", payload):
        return

    raw_case = payload.get("case")
    case = raw_case if isinstance(raw_case, str) else None

    text = await _page_one_text(document)
    sender_domain = await _sender_domain(session, document)
    await _classify_document(session, document, text, sender_domain, case=case)
    await finish_pipeline_stage(session, document, "classify", payload)
    await session.flush()


__all__ = ["classify_document"]
