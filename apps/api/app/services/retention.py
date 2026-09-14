"""Retention selection and raw-object purge operations."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.db.base import uuid7
from app.integrations.storage import Storage, get_storage
from app.models.document import Document, DocumentStatus
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.review import ReviewItem, ReviewKind
from app.models.tenant_settings import TenantSettings
from app.services.audit import audit, snapshot

_PIPELINE_STATUSES = frozenset({DocumentStatus.RECEIVED.value, DocumentStatus.PARSED.value})


@dataclass(frozen=True)
class PurgeResult:
    """The rows changed by one retention batch."""

    purged_ids: tuple[UUID, ...]
    blocked_ids: tuple[UUID, ...]


def _utc(value: datetime) -> datetime:
    """Return an aware UTC datetime for retention comparisons."""

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


async def select_expired(  # noqa: PLR0913 -- cursor and limit are continuation controls
    session: AsyncSession,
    tenant_settings: TenantSettings,
    now: datetime,
    *,
    after_created_at: datetime | None = None,
    after_id: UUID | None = None,
    limit: int | None = None,
) -> list[Document]:
    """Select raw documents older than one tenant's configured retention window.

    Pipeline and evidence guards are deliberately applied by :func:`purge` so
    those rows can receive a durable ``retention_blocked`` review item rather
    than silently disappearing from the retention sweep.
    """

    current = _utc(now)
    cutoff = current - timedelta(days=tenant_settings.retention_days)
    conditions = [
        Document.tenant_id == tenant_settings.tenant_id,
        Document.created_at < cutoff,
        Document.raw_deleted_at.is_(None),
    ]
    if after_created_at is not None:
        if after_id is None:
            raise ValueError("after_id is required when after_created_at is provided")
        conditions.append(
            or_(
                Document.created_at > _utc(after_created_at),
                and_(Document.created_at == _utc(after_created_at), Document.id > after_id),
            )
        )

    statement = select(Document).where(*conditions).order_by(Document.created_at, Document.id)
    if limit is not None:
        statement = statement.limit(limit)
    return list((await session.scalars(statement)).all())


async def _write_blocked_review(
    session: AsyncSession,
    document: Document,
    reason: str,
) -> None:
    """Create one idempotent review item for a retention guard."""

    statement = (
        insert(ReviewItem)
        .values(
            id=uuid7(),
            tenant_id=document.tenant_id,
            kind=ReviewKind.RETENTION_BLOCKED.value,
            subject_type="document",
            subject_id=document.id,
            reason=reason,
            dedupe_key=f"retention:{document.id}",
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "dedupe_key"])
    )
    await session.execute(statement)


async def purge(
    session: AsyncSession,
    docs: list[Document],
    *,
    storage: Storage | None = None,
    now: datetime | None = None,
) -> PurgeResult:
    """Delete raw objects and mark documents without deleting database rows.

    The caller owns the transaction and tenant context. Storage deletion is
    performed before the row mutation, and each successful purge gets exactly
    one append-only audit record. Guarded documents get a deduplicated review
    item instead.
    """

    if not docs:
        return PurgeResult(purged_ids=(), blocked_ids=())

    resolved_storage = storage or get_storage(get_settings())
    current = _utc(now or datetime.now(UTC))
    document_ids = [document.id for document in docs]
    recent_cutoff = current - timedelta(days=30)
    referenced = set(
        document_id
        for document_id in (
            await session.scalars(
                select(NegotiationMessage.document_id)
                .join(Negotiation, Negotiation.id == NegotiationMessage.negotiation_id)
                .where(
                    NegotiationMessage.document_id.in_(document_ids),
                    NegotiationMessage.created_at >= recent_cutoff,
                    Negotiation.state != NegotiationState.CLOSED.value,
                )
            )
        ).all()
        if document_id is not None
    )

    purged_ids: list[UUID] = []
    blocked_ids: list[UUID] = []
    for document in docs:
        if document.raw_deleted_at is not None:
            continue
        if document.status in _PIPELINE_STATUSES:
            await _write_blocked_review(
                session,
                document,
                "Document is still in the ingestion pipeline",
            )
            blocked_ids.append(document.id)
            continue
        if document.id in referenced:
            await _write_blocked_review(
                session,
                document,
                "Document is referenced by a recent open negotiation message",
            )
            blocked_ids.append(document.id)
            continue

        await run_in_threadpool(resolved_storage.delete, document.storage_key)
        document.raw_deleted_at = current
        await audit(
            session,
            action="document.raw_purged",
            entity_type="document",
            entity_id=document.id,
            after=cast(
                "dict[str, object]",
                snapshot({"storage_key": document.storage_key, "size": document.size}),
            ),
        )
        purged_ids.append(document.id)

    await session.flush()
    return PurgeResult(tuple(purged_ids), tuple(blocked_ids))


__all__ = ["PurgeResult", "purge", "select_expired"]
