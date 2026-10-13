"""Integration tests for sender verification and quarantine workflow (issue #220)."""

import hashlib
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from app.auth.principal import Principal
from app.config import Settings
from app.db.base import uuid7
from app.db.engine import _async_database_url
from app.db.tenant import with_tenant
from app.integrations.email_parse import ParsedEmail, Sender, store_parsed
from app.jobs.pipeline import (
    QuarantinedDocument,
    begin_pipeline_stage,
    ensure_not_quarantined,
    finish_pipeline_stage,
    start_pipeline,
    verify_sender_job,
)
from app.models.agent import AgentRun
from app.models.document import Document, DocumentKind, DocumentSource, DocumentStatus
from app.models.job import Job
from app.models.negotiation_policy import NegotiationPolicy
from app.models.review import ReviewItem, ReviewKind, ReviewStatus
from app.models.supplier import Supplier, SupplierContact
from app.models.tenant import Role, Tenant
from app.models.tenant_settings import TenantSettings
from app.schemas.review import MarkSenderTrustedAction
from app.seed.harbor_fresh import _reset_seeded, _seed_id, seed_tenant
from app.services.review import resolve
from app.services.sender_verification import verify_document_sender
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool


@pytest.fixture
async def seeded_tenant(
    engine: AsyncEngine, settings: Settings
) -> AsyncIterator[tuple[AsyncSession, Tenant]]:
    """A freshly seeded Harbor Fresh Foods tenant, committed for real."""
    del engine
    migrate_url = str(settings.DATABASE_URL_TEST_MIGRATE or settings.DATABASE_URL_TEST)
    migrate_engine = create_async_engine(_async_database_url(migrate_url), poolclass=NullPool)
    slug = f"sender-test-{uuid4().hex[:12]}"
    try:
        async with AsyncSession(migrate_engine, expire_on_commit=False) as session:
            result = await seed_tenant(slug, session=session)
            tenant = result.tenant
            tenant_id = tenant.id
            try:
                yield session, tenant
            finally:
                if session.in_transaction():
                    await session.rollback()
                async with with_tenant(session, tenant_id):
                    await session.execute(delete(Job).where(Job.tenant_id == tenant_id))
                    await session.execute(
                        delete(ReviewItem).where(ReviewItem.tenant_id == tenant_id)
                    )
                    await session.execute(delete(Document).where(Document.tenant_id == tenant_id))
                    await _reset_seeded(session, tenant_id)
                    await session.execute(
                        delete(SupplierContact).where(SupplierContact.tenant_id == tenant_id)
                    )
                    await session.execute(delete(Supplier).where(Supplier.tenant_id == tenant_id))
                    await session.execute(
                        delete(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
                    )
                    await session.execute(
                        delete(NegotiationPolicy).where(NegotiationPolicy.tenant_id == tenant_id)
                    )
                await session.execute(delete(Tenant).where(Tenant.id == tenant_id))
                await session.commit()
    finally:
        await migrate_engine.dispose()


async def test_seed_spoof_is_quarantined_with_review_item(
    seeded_tenant: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_tenant
    async with with_tenant(session, tenant.id):
        # Find the apex-pack-billing.example document seeded in Harbor Fresh
        docs = (
            await session.scalars(
                select(Document).where(
                    Document.tenant_id == tenant.id,
                    Document.filename == "apex_pack_billing_invoice.eml",
                )
            )
        ).all()
        assert len(docs) == 1, "Seeded spoof document not found"
        parent_doc = docs[0]

        assert parent_doc.status == DocumentStatus.QUARANTINED.value
        assert parent_doc.sender_status == "mismatch"

        # Check exactly one review item of kind sender_mismatch exists for it
        review_items = (
            await session.scalars(
                select(ReviewItem).where(
                    ReviewItem.tenant_id == tenant.id,
                    ReviewItem.subject_id == parent_doc.id,
                    ReviewItem.kind == ReviewKind.SENDER_MISMATCH.value,
                )
            )
        ).all()
        assert len(review_items) == 1
        # The supplier the email claims is kept, so Check can name it (#783).
        payload = review_items[0].payload or {}
        claimed = await session.get(Supplier, UUID(str(payload["claimed_supplier_id"])))
        assert claimed is not None
        assert claimed.name == "Apex Packaging Co"

        # No model call ran for the quarantined email (issue #220). The seed
        # also carries the mock's activity rows (#273) as ``model="seed"``;
        # those are display data, not calls, so they are excluded here.
        runs = (
            await session.scalars(
                select(AgentRun).where(
                    AgentRun.tenant_id == tenant.id,
                    AgentRun.model != "seed",
                )
            )
        ).all()
        assert len(runs) == 0

        # Check child PDF is also quarantined
        children = (
            await session.scalars(
                select(Document).where(
                    Document.tenant_id == tenant.id,
                    Document.parent_document_id == parent_doc.id,
                )
            )
        ).all()
        assert len(children) >= 1
        for child in children:
            assert child.status == DocumentStatus.QUARANTINED.value
            assert child.sender_status == "mismatch"


async def test_verified_sender_sets_supplier_and_continues(
    seeded_tenant: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_tenant
    async with with_tenant(session, tenant.id):
        # Find Meridian Supplies
        meridian = await session.scalar(
            select(Supplier).where(
                Supplier.tenant_id == tenant.id,
                Supplier.name == "Meridian Supplies",
            )
        )
        assert meridian is not None

        # Create an incoming parsed email from Meridian contact
        doc_id = uuid7()
        doc = Document(
            id=doc_id,
            tenant_id=tenant.id,
            storage_key=f"tenants/{tenant.id}/email/{doc_id}.eml",
            filename="meridian_quote.eml",
            mime="message/rfc822",
            sha256=hashlib.sha256(f"meridian_quote_{doc_id}".encode()).hexdigest(),
            source=DocumentSource.EMAIL.value,
            kind=DocumentKind.EMAIL.value,
            status=DocumentStatus.PARSED.value,
            meta={
                "original_from": {
                    "display_name": "Meridian Supplies",
                    "address": "quotes@meridiansupplies.example",
                },
                "headers_authenticated": True,
            },
        )
        session.add(doc)
        await session.flush()

        verdict = await verify_document_sender(session, doc.id)
        assert verdict.status == "verified"
        assert doc.sender_status == "verified"
        assert doc.supplier_id == meridian.id
        assert doc.meta["supplier_match"] == "sender_domain"

        # Classification is the pipeline's next stage, not enqueued here too (#595).
        job = await session.scalar(
            select(Job).where(
                Job.tenant_id == tenant.id,
                Job.idempotency_key == f"classify_document:{doc.id}",
            )
        )
        assert job is None


async def test_extract_stage_refuses_quarantined() -> None:
    quarantined_doc = Document(
        id=uuid7(),
        tenant_id=uuid7(),
        storage_key="test",
        sha256="test",
        status=DocumentStatus.QUARANTINED.value,
    )
    with pytest.raises(QuarantinedDocument):
        await ensure_not_quarantined(quarantined_doc)


async def test_mark_trusted_resolution_reprocesses(
    seeded_tenant: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_tenant
    async with with_tenant(session, tenant.id):
        apex = await session.scalar(
            select(Supplier).where(
                Supplier.tenant_id == tenant.id,
                Supplier.name == "Apex Packaging Co",
            )
        )
        assert apex is not None

        doc = await session.scalar(
            select(Document).where(
                Document.tenant_id == tenant.id,
                Document.filename == "apex_pack_billing_invoice.eml",
            )
        )
        assert doc is not None

        review_item = await session.scalar(
            select(ReviewItem).where(
                ReviewItem.tenant_id == tenant.id,
                ReviewItem.subject_id == doc.id,
                ReviewItem.kind == ReviewKind.SENDER_MISMATCH.value,
            )
        )
        assert review_item is not None

        user_id = _seed_id(tenant.id, "user:lena")

        actor = Principal(
            user_id=user_id,
            tenant_id=tenant.id,
            role=Role.ADMIN,
            is_operator=True,
        )
        action = MarkSenderTrustedAction(
            action="mark_sender_trusted",
            supplier_id=apex.id,
        )

        resolved_item = await resolve(session, review_item, action, actor)
        assert resolved_item.status == ReviewStatus.RESOLVED.value

        # Refresh document
        await session.refresh(doc)
        assert doc.status == DocumentStatus.RECEIVED.value
        assert doc.sender_status == "verified"
        assert doc.supplier_id == apex.id
        assert doc.meta["supplier_match"] == "buyer"

        # Verify new SupplierContact was inserted
        contact = await session.scalar(
            select(SupplierContact).where(
                SupplierContact.tenant_id == tenant.id,
                SupplierContact.supplier_id == apex.id,
                SupplierContact.email == "ap@apex-pack-billing.example",
            )
        )
        assert contact is not None

        # Verify parse_document job was queued
        job = await session.scalar(
            select(Job).where(
                Job.tenant_id == tenant.id,
                Job.idempotency_key == f"parse_document:{doc.id}:retry",
            )
        )
        assert job is not None
        assert job.name == "parse_document"


async def _jobs(session: AsyncSession, name: str, document_id: UUID) -> list[Job]:
    return list(
        (
            await session.scalars(
                select(Job).where(
                    Job.name == name, Job.payload["document_id"].astext == str(document_id)
                )
            )
        ).all()
    )


async def test_email_enqueues_one_sender_check_and_one_classify(
    seeded_tenant: tuple[AsyncSession, Tenant],
) -> None:
    """One email, one sender check and one classification, not two of each (#595)."""

    session, tenant = seeded_tenant
    async with with_tenant(session, tenant.id):
        doc_id = uuid7()
        doc = Document(
            id=doc_id,
            tenant_id=tenant.id,
            storage_key=f"tenants/{tenant.id}/email/{doc_id}.eml",
            filename="meridian_quote.eml",
            mime="message/rfc822",
            sha256=hashlib.sha256(f"meridian_pipeline_{doc_id}".encode()).hexdigest(),
            source=DocumentSource.EMAIL.value,
            kind=DocumentKind.EMAIL.value,
            status=DocumentStatus.RECEIVED.value,
            meta={},
        )
        session.add(doc)
        await session.flush()
        await start_pipeline(session, doc)
        (parse_job,) = await _jobs(session, "parse_document", doc.id)

        assert begin_pipeline_stage(doc, "parse", parse_job.payload)
        await store_parsed(
            session,
            doc,
            ParsedEmail(
                original_from=Sender("Meridian Supplies", "quotes@meridiansupplies.example"),
                original_date=None,
                original_message_id="<pipeline-1@meridiansupplies.example>",
                headers_authenticated=True,
                forwarded_by=None,
                subject="Quote",
                text="Please find our quote.",
                attachments=(),
                forward_kind="none",
            ),
        )
        await finish_pipeline_stage(session, doc, "parse", parse_job.payload)
        sender_checks = await _jobs(session, "verify_sender", doc.id)
        assert len(sender_checks) == 1

        await verify_sender_job(session, sender_checks[0].payload)

        assert len(await _jobs(session, "classify_document", doc.id)) == 1


async def test_verify_sender_is_idempotent_on_replay(
    seeded_tenant: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_tenant
    async with with_tenant(session, tenant.id):
        doc = await session.scalar(
            select(Document).where(
                Document.tenant_id == tenant.id,
                Document.filename == "apex_pack_billing_invoice.eml",
            )
        )
        assert doc is not None

        # Re-running verify_document_sender on the already quarantined doc should succeed
        # and not duplicate review items
        verdict = await verify_document_sender(session, doc.id)
        assert verdict.status == "mismatch"

        review_items = (
            await session.scalars(
                select(ReviewItem).where(
                    ReviewItem.tenant_id == tenant.id,
                    ReviewItem.subject_id == doc.id,
                    ReviewItem.kind == ReviewKind.SENDER_MISMATCH.value,
                )
            )
        ).all()
        assert len(review_items) == 1


async def test_unknown_sender_does_not_auto_create_supplier(
    seeded_tenant: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_tenant
    async with with_tenant(session, tenant.id):
        initial_supplier_count = len(
            (await session.scalars(select(Supplier).where(Supplier.tenant_id == tenant.id))).all()
        )
        initial_contact_count = len(
            (
                await session.scalars(
                    select(SupplierContact).where(SupplierContact.tenant_id == tenant.id)
                )
            ).all()
        )

        doc_id = uuid7()
        doc = Document(
            id=doc_id,
            tenant_id=tenant.id,
            storage_key=f"tenants/{tenant.id}/email/{doc_id}.eml",
            filename="unknown_supplier.eml",
            mime="message/rfc822",
            sha256=hashlib.sha256(f"unknown_doc_{doc_id}".encode()).hexdigest(),
            source=DocumentSource.EMAIL.value,
            kind=DocumentKind.EMAIL.value,
            status=DocumentStatus.PARSED.value,
            meta={
                "original_from": {
                    "display_name": "Unknown Partner",
                    "address": "sales@brandnewpartner.example",
                },
                "headers_authenticated": True,
            },
        )
        session.add(doc)
        await session.flush()

        verdict = await verify_document_sender(session, doc.id)
        assert verdict.status == "unknown"
        assert doc.sender_status == "unknown"
        assert doc.supplier_id is None

        # Confirm no new Supplier or SupplierContact was created
        final_supplier_count = len(
            (await session.scalars(select(Supplier).where(Supplier.tenant_id == tenant.id))).all()
        )
        final_contact_count = len(
            (
                await session.scalars(
                    select(SupplierContact).where(SupplierContact.tenant_id == tenant.id)
                )
            ).all()
        )
        assert final_supplier_count == initial_supplier_count
        assert final_contact_count == initial_contact_count


COVERS: list[str] = []
