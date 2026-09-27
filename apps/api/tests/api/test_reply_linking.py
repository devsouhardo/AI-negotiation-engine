"""Linking an inbound email to the negotiation it replies to."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from app.db.tenant import with_tenant
from app.models.document import Document
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.services.reply_linking import link_reply
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant_and_user(db: AsyncSession, label: str) -> tuple[Tenant, AppUser]:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(f"Reply link {label} {suffix}", f"reply-link-{label}-{suffix}")
    user = AppUser(
        auth_user_id=f"reply-link-user-{label}-{suffix}",
        email=f"{label}-{suffix}@example.test",
        name="Reply Link Test User",
    )
    db.add_all([tenant, user])
    await db.flush()
    await db.commit()
    return tenant, user


async def _negotiation(  # noqa: PLR0913 -- test helper mirrors the constructor's fields
    db: AsyncSession,
    tenant: Tenant,
    user: AppUser,
    supplier: Supplier,
    item: CanonicalItem,
    *,
    state: NegotiationState = NegotiationState.SENT,
) -> Negotiation:
    negotiation = Negotiation.new(
        tenant_id=tenant.id,
        supplier_id=supplier.id,
        canonical_item_id=item.id,
        owner_user_id=user.id,
        currency="USD",
        state=state,
    )
    async with with_tenant(db, tenant.id):
        db.add(negotiation)
        await db.flush()
    return negotiation


async def _sent_message(
    db: AsyncSession,
    tenant: Tenant,
    negotiation: Negotiation,
    *,
    message_id: str | None,
    sent_at: datetime | None = None,
) -> NegotiationMessage:
    message = NegotiationMessage.new(
        tenant_id=tenant.id,
        negotiation_id=negotiation.id,
        round=negotiation.round,
        direction="out",
        status="sent",
        body="Our ask.",
        message_id=message_id,
        sent_at=sent_at or datetime.now(UTC),
    )
    async with with_tenant(db, tenant.id):
        db.add(message)
        await db.flush()
    return message


async def _document(
    db: AsyncSession,
    tenant: Tenant,
    *,
    meta: dict[str, object],
    supplier_id: UUID | None = None,
) -> Document:
    document = Document.new(
        tenant.id,
        storage_key=f"tenants/{tenant.id}/email/{uuid4()}.eml",
        filename="reply.eml",
        mime="message/rfc822",
        size=10,
        sha256=uuid4().hex,
        source="email",
        kind="email",
        status="received",
        supplier_id=supplier_id,
        meta=meta,
    )
    async with with_tenant(db, tenant.id):
        db.add(document)
        await db.flush()
        await db.refresh(document)
    return document


@pytest.mark.asyncio
async def test_in_reply_to_links(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "in-reply-to")
    supplier = Supplier.new(tenant_id=tenant.id, name="Meridian", normalized_name="meridian")
    item = CanonicalItem.new(tenant_id=tenant.id, name="Chicken breast", base_unit="lb")
    async with with_tenant(db, tenant.id):
        db.add_all([supplier, item])
        await db.flush()
    negotiation = await _negotiation(db, tenant, user, supplier, item)
    sent = await _sent_message(db, tenant, negotiation, message_id="<ask-1@ledgercross.example>")

    document = await _document(
        db,
        tenant,
        meta={"in_reply_to": sent.message_id, "references": [], "subject": "Re: quote"},
    )

    async with with_tenant(db, tenant.id):
        linked = await link_reply(db, document)

    assert linked is not None
    assert linked.id == negotiation.id


@pytest.mark.asyncio
async def test_references_header_links(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "references")
    supplier = Supplier.new(tenant_id=tenant.id, name="Meridian", normalized_name="meridian")
    item = CanonicalItem.new(tenant_id=tenant.id, name="Chicken breast", base_unit="lb")
    async with with_tenant(db, tenant.id):
        db.add_all([supplier, item])
        await db.flush()
    negotiation = await _negotiation(db, tenant, user, supplier, item)
    sent = await _sent_message(db, tenant, negotiation, message_id="<ask-2@ledgercross.example>")

    document = await _document(
        db,
        tenant,
        meta={
            "in_reply_to": None,
            "references": ["<something-else@x>", sent.message_id],
            "subject": "Re: quote",
        },
    )

    async with with_tenant(db, tenant.id):
        linked = await link_reply(db, document)

    assert linked is not None
    assert linked.id == negotiation.id


@pytest.mark.asyncio
async def test_reference_token_links(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "token")
    supplier = Supplier.new(tenant_id=tenant.id, name="Meridian", normalized_name="meridian")
    item = CanonicalItem.new(tenant_id=tenant.id, name="Chicken breast", base_unit="lb")
    async with with_tenant(db, tenant.id):
        db.add_all([supplier, item])
        await db.flush()
    negotiation = await _negotiation(db, tenant, user, supplier, item)
    await _sent_message(db, tenant, negotiation, message_id="<ask-3@ledgercross.example>")

    document = await _document(
        db,
        tenant,
        meta={
            "in_reply_to": "<not-ours@somewhere.example>",
            "references": [],
            "subject": f"Re: quote [{negotiation.id}]",
        },
    )

    async with with_tenant(db, tenant.id):
        linked = await link_reply(db, document)

    assert linked is not None
    assert linked.id == negotiation.id


@pytest.mark.asyncio
async def test_supplier_single_candidate_links_else_none(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "single")
    supplier = Supplier.new(tenant_id=tenant.id, name="Meridian", normalized_name="meridian")
    item_a = CanonicalItem.new(tenant_id=tenant.id, name="Chicken breast", base_unit="lb")
    item_b = CanonicalItem.new(tenant_id=tenant.id, name="Canned tomatoes", base_unit="case")
    async with with_tenant(db, tenant.id):
        db.add_all([supplier, item_a, item_b])
        await db.flush()

    negotiation = await _negotiation(db, tenant, user, supplier, item_a)
    await _sent_message(db, tenant, negotiation, message_id="<ask-4@ledgercross.example>")

    document = await _document(
        db,
        tenant,
        meta={"in_reply_to": None, "references": [], "subject": "Re: our chat"},
        supplier_id=supplier.id,
    )

    async with with_tenant(db, tenant.id):
        linked = await link_reply(db, document)

    assert linked is not None
    assert linked.id == negotiation.id

    # A second open negotiation with the same supplier makes the match
    # ambiguous, so neither is linked.
    negotiation_b = await _negotiation(db, tenant, user, supplier, item_b)
    await _sent_message(db, tenant, negotiation_b, message_id="<ask-5@ledgercross.example>")

    document_ambiguous = await _document(
        db,
        tenant,
        meta={"in_reply_to": None, "references": [], "subject": "Re: our chat"},
        supplier_id=supplier.id,
    )

    async with with_tenant(db, tenant.id):
        ambiguous = await link_reply(db, document_ambiguous)

    assert ambiguous is None


@pytest.mark.asyncio
async def test_no_match_stays_unlinked(db: AsyncSession) -> None:
    tenant, _user = await _tenant_and_user(db, "unlinked")
    document = await _document(
        db,
        tenant,
        meta={"in_reply_to": None, "references": [], "subject": "Hello"},
    )

    async with with_tenant(db, tenant.id):
        linked = await link_reply(db, document)

    assert linked is None


@pytest.mark.asyncio
async def test_supplier_match_ignores_stale_sent_message(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "stale")
    supplier = Supplier.new(tenant_id=tenant.id, name="Meridian", normalized_name="meridian")
    item = CanonicalItem.new(tenant_id=tenant.id, name="Chicken breast", base_unit="lb")
    async with with_tenant(db, tenant.id):
        db.add_all([supplier, item])
        await db.flush()
    negotiation = await _negotiation(db, tenant, user, supplier, item)
    await _sent_message(
        db,
        tenant,
        negotiation,
        message_id="<ask-old@ledgercross.example>",
        sent_at=datetime.now(UTC) - timedelta(days=45),
    )

    document = await _document(
        db,
        tenant,
        meta={"in_reply_to": None, "references": [], "subject": "Re: our chat"},
        supplier_id=supplier.id,
    )

    async with with_tenant(db, tenant.id):
        linked = await link_reply(db, document)

    assert linked is None


__all__: list[str] = []

COVERS: list[str] = []
