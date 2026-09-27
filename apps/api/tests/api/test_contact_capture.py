"""Supplier contact capture from inbound messages test suite.

Epic #137, Issue #212.
Exercises attribute_sender and capture_contact services:
- Known domain matching and inbound contact upsert with audit log
- Idempotent upsert incrementing seen_count and updating last_seen_at
- Free-mail domain rejection
- Ambiguous domain routing to review queue (sender_mismatch)
- Quarantined document skipping
- Buyer's own domain guard (Membership / AppUser)
- Display name ignored for attribution decisions
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from app.db.base import uuid7
from app.db.tenant import with_tenant
from app.integrations.email_parse import Sender
from app.models.audit import AuditLog
from app.models.document import Document, DocumentStatus
from app.models.review import ReviewItem, ReviewKind
from app.models.supplier import ContactSource, Supplier, SupplierContact
from app.models.tenant import AppUser, Membership, Tenant
from app.services.supplier_contacts import attribute_sender, capture_contact
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    """Create a tenant using an application-generated UUID."""
    suffix = uuid4().hex[:8]
    tenant = Tenant(
        id=uuid7(),
        name=f"Supplier Contact {label} {suffix}",
        slug=f"supplier-contact-{label}-{suffix}",
        auth_org_id=f"org-contact-{label}-{suffix}",
        ingest_key=f"ingest-key-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


def _make_document(
    tenant_id: UUID,
    header_from: str,
    status: str = DocumentStatus.RECEIVED.value,
) -> Document:
    """Build an in-memory document with header_from metadata."""
    return Document.new(
        tenant_id=tenant_id,
        storage_key=f"test/doc-{uuid4().hex[:8]}.eml",
        filename="message.eml",
        sha256=uuid4().hex,
        source="email",
        kind="email",
        status=status,
        meta={"header_from": header_from},
    )


@pytest.mark.asyncio
async def test_known_domain_attributes_and_inserts_contact(db: AsyncSession) -> None:
    tenant = await _tenant(db, "known-domain")
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id,
            name="Meridian Supplies",
            normalized_name="meridian supplies",
        )
        db.add(supplier)
        await db.flush()

        existing_contact = SupplierContact.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            email="quotes@meridiansupplies.example",
            name="Meridian Quotes",
            source=ContactSource.MANUAL,
        )
        db.add(existing_contact)

        doc = _make_document(
            tenant.id,
            header_from="Meridian Sales <sales@meridiansupplies.example>",
        )
        db.add(doc)
        await db.flush()

        # 1. attribute_sender returns the matching supplier
        attributed = await attribute_sender(db, doc)
        assert attributed is not None
        assert attributed.id == supplier.id

        # 2. capture_contact inserts new contact with source=inbound, seen_count=1
        seen_at = datetime(2026, 9, 16, 10, 0, tzinfo=UTC)
        sender = Sender(display_name="Meridian Sales", address="sales@meridiansupplies.example")
        contact = await capture_contact(db, attributed, sender, seen_at)

        assert contact.email == "sales@meridiansupplies.example"
        assert contact.name == "Meridian Sales"
        assert contact.source == "inbound"
        assert contact.seen_count == 1
        assert contact.last_seen_at == seen_at
        assert contact.supplier_id == supplier.id

        # 3. Assert one audit_log row written for supplier_contact.captured
        audit_row = (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.action == "supplier_contact.captured",
                    AuditLog.entity_id == contact.id,
                )
            )
        ).scalar_one_or_none()
        assert audit_row is not None
        assert audit_row.entity_type == "supplier_contact"


@pytest.mark.asyncio
async def test_existing_contact_increments_seen_count(db: AsyncSession) -> None:
    tenant = await _tenant(db, "seen-count")
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id,
            name="Apex Packaging",
            normalized_name="apex packaging",
        )
        db.add(supplier)
        await db.flush()

        seen_at_1 = datetime(2026, 9, 1, 8, 30, tzinfo=UTC)
        sender = Sender(display_name="Apex Rep", address="rep@apexpack.example")

        # First capture: creates the contact, sets seen_count=1
        contact1 = await capture_contact(db, supplier, sender, seen_at_1)
        assert contact1.seen_count == 1
        assert contact1.last_seen_at == seen_at_1

        # Second capture: increments seen_count=2, updates last_seen_at
        seen_at_2 = datetime(2026, 9, 16, 14, 15, tzinfo=UTC)
        sender_updated_name = Sender(
            display_name="Apex Representative",
            address="rep@apexpack.example",
        )
        contact2 = await capture_contact(db, supplier, sender_updated_name, seen_at_2)

        assert contact2.id == contact1.id
        assert contact2.seen_count == 2
        assert contact2.last_seen_at == seen_at_2
        # Keeps the existing display name because it was not null
        assert contact2.name == "Apex Rep"

        # Unique constraint holds: only one row in database
        contacts = (
            (
                await db.execute(
                    select(SupplierContact).where(
                        SupplierContact.tenant_id == tenant.id,
                        SupplierContact.supplier_id == supplier.id,
                        SupplierContact.email == "rep@apexpack.example",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(contacts) == 1

        # No second audit row is written (only 1 row for initial capture)
        audit_rows = (
            (
                await db.execute(
                    select(AuditLog).where(
                        AuditLog.action == "supplier_contact.captured",
                        AuditLog.entity_id == contact1.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(audit_rows) == 1


@pytest.mark.asyncio
async def test_free_mail_domain_not_attributed(db: AsyncSession) -> None:
    tenant = await _tenant(db, "free-mail")
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id,
            name="Freelance Vendor",
            normalized_name="freelance vendor",
        )
        db.add(supplier)
        await db.flush()

        contact = SupplierContact.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            email="vendor@gmail.com",
            source=ContactSource.MANUAL,
        )
        db.add(contact)

        doc = _make_document(
            tenant.id,
            header_from="Vendor <vendor@gmail.com>",
        )
        db.add(doc)
        await db.flush()

        attributed = await attribute_sender(db, doc)
        assert attributed is None


@pytest.mark.asyncio
async def test_ambiguous_domain_creates_review_item(db: AsyncSession) -> None:
    tenant = await _tenant(db, "ambiguous")
    async with with_tenant(db, tenant.id):
        supplier_a = Supplier.new(
            tenant_id=tenant.id,
            name="Supplier Alpha",
            normalized_name="supplier alpha",
        )
        supplier_b = Supplier.new(
            tenant_id=tenant.id,
            name="Supplier Beta",
            normalized_name="supplier beta",
        )
        db.add_all([supplier_a, supplier_b])
        await db.flush()

        contact_a = SupplierContact.new(
            tenant_id=tenant.id,
            supplier_id=supplier_a.id,
            email="sales@shared-group.example",
            source=ContactSource.MANUAL,
        )
        contact_b = SupplierContact.new(
            tenant_id=tenant.id,
            supplier_id=supplier_b.id,
            email="support@shared-group.example",
            source=ContactSource.MANUAL,
        )
        db.add_all([contact_a, contact_b])

        doc = _make_document(
            tenant.id,
            header_from="Contact <dispatch@shared-group.example>",
        )
        db.add(doc)
        await db.flush()

        attributed = await attribute_sender(db, doc)
        assert attributed is None

        # Verify a ReviewItem was created with kind=sender_mismatch, reason=ambiguous_domain
        review = (
            await db.execute(
                select(ReviewItem).where(
                    ReviewItem.tenant_id == tenant.id,
                    ReviewItem.dedupe_key == f"sender_mismatch:document:{doc.id}",
                )
            )
        ).scalar_one_or_none()
        assert review is not None
        assert review.kind == ReviewKind.SENDER_MISMATCH.value
        assert review.subject_type == "document"
        assert review.subject_id == doc.id
        assert review.reason == "ambiguous_domain"


@pytest.mark.asyncio
async def test_quarantined_document_skipped(db: AsyncSession) -> None:
    tenant = await _tenant(db, "quarantine")
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id,
            name="Safe Supplier",
            normalized_name="safe supplier",
        )
        db.add(supplier)
        await db.flush()

        contact = SupplierContact.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            email="orders@safesupplier.example",
            source=ContactSource.MANUAL,
        )
        db.add(contact)

        doc = _make_document(
            tenant.id,
            header_from="Malicious Sender <orders@safesupplier.example>",
            status=DocumentStatus.QUARANTINED.value,
        )
        db.add(doc)
        await db.flush()

        attributed = await attribute_sender(db, doc)
        assert attributed is None

        # Confirm no review items created
        reviews = (
            (
                await db.execute(
                    select(ReviewItem).where(
                        ReviewItem.tenant_id == tenant.id,
                        ReviewItem.subject_id == doc.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(reviews) == 0


@pytest.mark.asyncio
async def test_buyer_own_domain_skipped(db: AsyncSession) -> None:
    tenant = await _tenant(db, "buyer-domain")
    async with with_tenant(db, tenant.id):
        # Buyer user belonging to tenant with domain harborfresh.example
        buyer = AppUser(
            auth_user_id=f"auth-buyer-{uuid4().hex[:8]}",
            email="buyer@harborfresh.example",
            name="Harbor Buyer",
        )
        db.add(buyer)
        await db.flush()

        membership = Membership(
            tenant_id=tenant.id,
            user_id=buyer.id,
            role="buyer",
        )
        db.add(membership)

        # A supplier contact exists with the same domain
        supplier = Supplier.new(
            tenant_id=tenant.id,
            name="Internal Supplier",
            normalized_name="internal supplier",
        )
        db.add(supplier)
        await db.flush()

        contact = SupplierContact.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            email="procurement@harborfresh.example",
            source=ContactSource.MANUAL,
        )
        db.add(contact)

        # Inbound email from harborfresh.example
        doc = _make_document(
            tenant.id,
            header_from="Internal Staff <colleague@harborfresh.example>",
        )
        db.add(doc)
        await db.flush()

        attributed = await attribute_sender(db, doc)
        assert attributed is None


@pytest.mark.asyncio
async def test_display_name_not_used_for_attribution(db: AsyncSession) -> None:
    tenant = await _tenant(db, "display-name")
    async with with_tenant(db, tenant.id):
        supplier_a = Supplier.new(
            tenant_id=tenant.id,
            name="Acme Corp",
            normalized_name="acme corp",
        )
        supplier_b = Supplier.new(
            tenant_id=tenant.id,
            name="Apex Packaging",
            normalized_name="apex packaging",
        )
        db.add_all([supplier_a, supplier_b])
        await db.flush()

        # Supplier A has a contact on acme.example
        contact_a = SupplierContact.new(
            tenant_id=tenant.id,
            supplier_id=supplier_a.id,
            email="sales@acme.example",
            source=ContactSource.MANUAL,
        )
        # Supplier B has a contact on apexpack.example
        contact_b = SupplierContact.new(
            tenant_id=tenant.id,
            supplier_id=supplier_b.id,
            email="sales@apexpack.example",
            source=ContactSource.MANUAL,
        )
        db.add_all([contact_a, contact_b])

        # Document header display name claims "Acme Corp" but address domain is apexpack.example
        doc = _make_document(
            tenant.id,
            header_from="Acme Corp <ops@apexpack.example>",
        )
        db.add(doc)
        await db.flush()

        attributed = await attribute_sender(db, doc)
        # Domain wins: Supplier B is returned, not Supplier A
        assert attributed is not None
        assert attributed.id == supplier_b.id


COVERS: list[str] = []
