"""Retention sweep tests for raw object deletion and retention guards."""

from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID, uuid4

import pytest
from app.db.tenant import with_tenant
from app.integrations.storage import Storage
from app.jobs import retention as retention_job
from app.models.audit import AuditLog
from app.models.document import Document, DocumentStatus
from app.models.item import CanonicalItem
from app.models.job import Job
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.review import ReviewItem, ReviewKind
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.models.tenant_settings import TenantSettings
from app.services.retention import purge, select_expired
from freezegun import freeze_time
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class FakeStorage:
    """Small synchronous storage double matching the production client."""

    def __init__(self) -> None:
        self.deleted: list[str] = []

    def delete(self, key: str) -> None:
        self.deleted.append(key)


def _storage(fake: FakeStorage) -> Storage:
    """Type the lightweight double as the production storage boundary."""

    return cast("Storage", fake)


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Retention {label} {suffix}",
        auth_org_id=f"retention-{label}-{suffix}",
        slug=f"retention-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


def _document(
    tenant_id: UUID,
    *,
    created_at: datetime,
    status: DocumentStatus = DocumentStatus.EXTRACTED,
    suffix: str | None = None,
) -> Document:
    token = suffix or uuid4().hex
    return Document(
        tenant_id=tenant_id,
        storage_key=f"t/{tenant_id}/doc/{token}/raw.eml",
        filename="raw.eml",
        mime="message/rfc822",
        size=128,
        sha256=(token + "0" * 64)[:64],
        status=status.value,
        created_at=created_at,
        updated_at=created_at,
    )


async def _settings(db: AsyncSession, tenant: Tenant, days: int = 30) -> TenantSettings:
    async with with_tenant(db, tenant.id):
        settings = TenantSettings.new(tenant.id)
        settings.retention_days = days
        db.add(settings)
        await db.flush()
    return settings


@freeze_time("2026-09-14 12:00:00+00:00")
@pytest.mark.asyncio
async def test_expired_document_object_deleted_and_marked(db: AsyncSession) -> None:
    now = datetime.now(UTC)
    tenant = await _tenant(db, "expired")
    settings = await _settings(db, tenant)
    document = _document(tenant.id, created_at=now - timedelta(days=31))
    storage = FakeStorage()
    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
        candidates = await select_expired(db, settings, now)
        await purge(db, candidates, storage=_storage(storage), now=now)

    assert storage.deleted == [document.storage_key]
    assert document.raw_deleted_at == now


@freeze_time("2026-09-14 12:00:00+00:00")
@pytest.mark.asyncio
async def test_not_expired_untouched(db: AsyncSession) -> None:
    now = datetime.now(UTC)
    tenant = await _tenant(db, "fresh")
    settings = await _settings(db, tenant)
    document = _document(tenant.id, created_at=now - timedelta(days=29))
    storage = FakeStorage()
    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
        candidates = await select_expired(db, settings, now)
        await purge(db, candidates, storage=_storage(storage), now=now)

    assert candidates == []
    assert storage.deleted == []
    assert document.raw_deleted_at is None


@freeze_time("2026-09-14 12:00:00+00:00")
@pytest.mark.asyncio
async def test_in_pipeline_document_skipped_with_review_item(db: AsyncSession) -> None:
    now = datetime.now(UTC)
    tenant = await _tenant(db, "pipeline")
    settings = await _settings(db, tenant)
    document = _document(
        tenant.id,
        created_at=now - timedelta(days=31),
        status=DocumentStatus.RECEIVED,
    )
    storage = FakeStorage()
    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
        candidates = await select_expired(db, settings, now)
        await purge(db, candidates, storage=_storage(storage), now=now)
        review = await db.scalar(
            select(ReviewItem).where(ReviewItem.dedupe_key == f"retention:{document.id}")
        )

    assert storage.deleted == []
    assert document.raw_deleted_at is None
    assert review is not None
    assert review.kind == ReviewKind.RETENTION_BLOCKED.value


@freeze_time("2026-09-14 12:00:00+00:00")
@pytest.mark.asyncio
async def test_sweep_without_a_tenant_runs_every_tenant(db: AsyncSession) -> None:
    """The cron's tenant-less sweep read the tenant ids, which opened a transaction,
    and the first tenant's with_tenant then failed to begin its own: production's
    first-boot sweep died this way after every deploy (2026-10-07, 2026-10-08)."""

    tenant = await _tenant(db, "every-tenant")
    await _settings(db, tenant)

    await retention_job.retention_sweep(db, {"dry_run": True})


async def test_dry_run_writes_nothing(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(UTC)
    tenant = await _tenant(db, "dry-run")
    await _settings(db, tenant)
    document = _document(tenant.id, created_at=now - timedelta(days=31))
    storage = FakeStorage()
    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
    monkeypatch.setattr(retention_job, "get_storage", lambda *_: storage)

    await retention_job.retention_sweep(
        db,
        {"tenant_id": str(tenant.id), "dry_run": True},
    )

    async with with_tenant(db, tenant.id):
        assert document.raw_deleted_at is None
        assert (
            await db.scalar(
                select(AuditLog.id).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "document.raw_purged",
                )
            )
            is None
        )
        assert (
            await db.scalar(select(ReviewItem.id).where(ReviewItem.tenant_id == tenant.id)) is None
        )
    assert storage.deleted == []
    assert (
        await db.scalar(select(Job.id).where(Job.idempotency_key.like(f"retention:{tenant.id}:%")))
        is None
    )


@freeze_time("2026-09-14 12:00:00+00:00")
@pytest.mark.asyncio
async def test_batch_continuation_enqueued_when_more_than_200(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    tenant = await _tenant(db, "batch")
    await _settings(db, tenant)
    documents = [
        _document(tenant.id, created_at=now - timedelta(days=31), suffix=f"{index:064d}")
        for index in range(201)
    ]
    storage = FakeStorage()
    async with with_tenant(db, tenant.id):
        db.add_all(documents)
        await db.flush()
    monkeypatch.setattr(retention_job, "get_storage", lambda *_: storage)

    await retention_job.retention_sweep(db, {"tenant_id": str(tenant.id)})

    assert len(storage.deleted) == 200
    continuation = await db.scalar(
        select(Job).where(Job.name == "retention_sweep", Job.tenant_id == tenant.id)
    )
    assert continuation is not None
    assert continuation.payload["tenant_id"] == str(tenant.id)
    assert "cursor_id" in continuation.payload


@freeze_time("2026-09-14 12:00:00+00:00")
@pytest.mark.asyncio
async def test_evidence_referenced_recent_negotiation_skipped(
    db: AsyncSession,
) -> None:
    now = datetime.now(UTC)
    tenant = await _tenant(db, "evidence")
    settings = await _settings(db, tenant)
    user = AppUser(
        auth_user_id=f"retention-user-{uuid4().hex}",
        email="retention@example.test",
        name="Retention User",
    )
    supplier = Supplier.new(
        tenant_id=tenant.id,
        name="Retention Supplier",
        normalized_name=f"retention-supplier-{uuid4().hex}",
    )
    item = CanonicalItem.new(tenant_id=tenant.id, name="Retention Item", base_unit="each")
    document = _document(tenant.id, created_at=now - timedelta(days=31))
    async with with_tenant(db, tenant.id):
        db.add_all([user, supplier, item, document])
        await db.flush()
        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,
            currency="USD",
            state=NegotiationState.INITIATED,
        )
        db.add(negotiation)
        await db.flush()
        message = NegotiationMessage.new(
            tenant_id=tenant.id,
            negotiation_id=negotiation.id,
            round=1,
            direction="in",
            status="received",
            body="Recent evidence",
            document_id=document.id,
        )
        message.created_at = now - timedelta(days=1)
        db.add(message)
        await db.flush()
        storage = FakeStorage()
        await purge(
            db,
            await select_expired(db, settings, now),
            storage=_storage(storage),
            now=now,
        )
        review = await db.scalar(
            select(ReviewItem).where(ReviewItem.dedupe_key == f"retention:{document.id}")
        )

    assert storage.deleted == []
    assert review is not None
    assert review.kind == ReviewKind.RETENTION_BLOCKED.value


@freeze_time("2026-09-14 12:00:00+00:00")
@pytest.mark.asyncio
async def test_audit_row_per_purge(db: AsyncSession) -> None:
    now = datetime.now(UTC)
    tenant = await _tenant(db, "audit")
    settings = await _settings(db, tenant)
    documents = [
        _document(tenant.id, created_at=now - timedelta(days=31), suffix=f"audit-{index}")
        for index in range(2)
    ]
    storage = FakeStorage()
    async with with_tenant(db, tenant.id):
        db.add_all(documents)
        await db.flush()
        await purge(
            db,
            await select_expired(db, settings, now),
            storage=_storage(storage),
            now=now,
        )
        audits = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "document.raw_purged",
                )
            )
        ).all()

    assert len(storage.deleted) == 2
    assert len(audits) == 2
    # Keyed, not zipped: the audit rows come back in no particular order (#591).
    assert {audit.entity_id: audit.after for audit in audits} == {
        document.id: {"storage_key": document.storage_key, "size": 128} for document in documents
    }


COVERS: list[str] = []
