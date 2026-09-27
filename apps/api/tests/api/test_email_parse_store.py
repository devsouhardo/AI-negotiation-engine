"""Persistence tests for storing a parsed email's children and metadata."""

import hashlib
from typing import cast
from uuid import uuid4

import pytest
from app.db.tenant import with_tenant
from app.integrations.email_parse import Attachment, ParsedEmail, Sender, store_parsed
from app.models.document import Document, DocumentKind, DocumentSource, DocumentStatus
from app.models.job import Job
from app.models.tenant import Tenant
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Email parse {label} {suffix}",
        auth_org_id=f"email-parse-{label}-{suffix}",
        slug=f"email-parse-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


def _parent_document(tenant_id: object) -> Document:
    return Document(
        tenant_id=tenant_id,
        storage_key=f"tenants/{tenant_id}/email/{uuid4()}.eml",
        filename="message.eml",
        mime="message/rfc822",
        size=1024,
        sha256=uuid4().hex + uuid4().hex,
        source=DocumentSource.EMAIL.value,
        kind=DocumentKind.EMAIL.value,
        status=DocumentStatus.RECEIVED.value,
        meta={},
    )


def _attachment(content: bytes, filename: str) -> Attachment:
    return Attachment(
        filename=filename,
        mime="application/pdf",
        content=content,
        sha256=hashlib.sha256(content).hexdigest(),
    )


def _parsed(attachments: tuple[Attachment, ...]) -> ParsedEmail:
    return ParsedEmail(
        original_from=Sender(display_name="Meridian Sales", address="sales@meridian.example"),
        original_date=None,
        original_message_id="<quote-1@meridian.example>",
        headers_authenticated=True,
        forwarded_by=None,
        subject="Quote",
        text="Attached is our quote.",
        attachments=attachments,
        forward_kind="none",
    )


@pytest.mark.asyncio
async def test_children_created_with_parent_link_and_jobs(db: AsyncSession) -> None:
    tenant = await _tenant(db, "children")

    async with with_tenant(db, tenant.id):
        parent = _parent_document(tenant.id)
        db.add(parent)
        await db.flush()

        parsed = _parsed(
            (
                _attachment(b"%PDF-1.4 one", "one.pdf"),
                _attachment(b"%PDF-1.4 two", "two.pdf"),
            )
        )
        child_ids = await store_parsed(db, parent, parsed)

        assert len(child_ids) == 2

        children = (
            await db.scalars(select(Document).where(Document.parent_document_id == parent.id))
        ).all()
        assert len(children) == 2
        assert {child.id for child in children} == set(child_ids)
        for child in children:
            assert child.tenant_id == tenant.id
            assert child.source == parent.source
            assert child.kind == DocumentKind.UNKNOWN.value
            assert child.status == DocumentStatus.RECEIVED.value

        jobs = (
            await db.scalars(
                select(Job).where(Job.name == "parse_document", Job.tenant_id == tenant.id)
            )
        ).all()
        assert len(jobs) == 2

        await db.refresh(parent)
        assert parent.status == DocumentStatus.PARSED.value
        original_from = cast("dict[str, str]", parent.meta["original_from"])
        assert original_from["address"] == "sales@meridian.example"
        assert parent.meta["headers_authenticated"] is True
        assert parent.meta["forward_kind"] == "none"
        attachment_ids = cast("list[str]", parent.meta["attachment_document_ids"])
        assert set(attachment_ids) == {str(cid) for cid in child_ids}


@pytest.mark.asyncio
async def test_duplicate_attachment_links_existing_document(db: AsyncSession) -> None:
    tenant = await _tenant(db, "dup")

    shared_content = b"%PDF-1.4 shared attachment bytes"

    async with with_tenant(db, tenant.id):
        parent_one = _parent_document(tenant.id)
        db.add(parent_one)
        await db.flush()
        parsed_one = _parsed((_attachment(shared_content, "shared.pdf"),))
        first_ids = await store_parsed(db, parent_one, parsed_one)

        parent_two = _parent_document(tenant.id)
        db.add(parent_two)
        await db.flush()
        parsed_two = _parsed((_attachment(shared_content, "shared.pdf"),))
        second_ids = await store_parsed(db, parent_two, parsed_two)

        assert first_ids == second_ids

        count = await db.scalar(
            select(func.count())
            .select_from(Document)
            .where(
                Document.tenant_id == tenant.id,
                Document.sha256 == hashlib.sha256(shared_content).hexdigest(),
            )
        )
        assert count == 1

        await db.refresh(parent_one)
        await db.refresh(parent_two)
        assert parent_one.meta["attachment_document_ids"] == [str(first_ids[0])]
        assert parent_two.meta["attachment_document_ids"] == [str(second_ids[0])]


@pytest.mark.asyncio
async def test_store_is_idempotent(db: AsyncSession) -> None:
    tenant = await _tenant(db, "idempotent")

    async with with_tenant(db, tenant.id):
        parent = _parent_document(tenant.id)
        db.add(parent)
        await db.flush()

        parsed = _parsed((_attachment(b"%PDF-1.4 idempotent", "one.pdf"),))
        first_ids = await store_parsed(db, parent, parsed)
        second_ids = await store_parsed(db, parent, parsed)

        assert first_ids == second_ids

        document_count = await db.scalar(
            select(func.count()).select_from(Document).where(Document.tenant_id == tenant.id)
        )
        assert document_count == 2  # one parent, one child

        job_count = await db.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.name == "parse_document", Job.tenant_id == tenant.id)
        )
        assert job_count == 1


COVERS: list[str] = []
