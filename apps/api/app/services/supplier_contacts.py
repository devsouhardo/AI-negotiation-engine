"""Supplier contact capture and sender attribution service.

Epic #137, Issue #212.
Provides deterministic attribution of inbound email senders to known suppliers
by matching the sender domain against existing supplier contacts, and idempotent
upsert of captured contacts with seen_count tracking and audit logging.

Integration hook point for #210/#220:
In app/services/review.py::_attribute_supplier, after document.supplier_id is set,
capture_contact can be called using the document's header_from sender.
When the document pipeline (#210) lands, its per-document sender-check stage calls
attribute_sender then capture_contact for the domain-match branch.
"""

import email.utils
from datetime import datetime
from typing import cast

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import uuid7
from app.integrations.email_parse import Sender
from app.models.document import Document, DocumentStatus
from app.models.review import ReviewKind
from app.models.supplier import ContactSource, Supplier, SupplierContact
from app.models.tenant import AppUser, Membership
from app.services.audit import audit, snapshot
from app.services.review import route_to_review

_FREE_MAIL_DOMAINS: frozenset[str] = frozenset(
    {
        "gmail.com",
        "outlook.com",
        "yahoo.com",
        "hotmail.com",
        "icloud.com",
    }
)


def _extract_domain(document: Document) -> str | None:
    """Parse sender address from document metadata and extract its domain."""
    header_from = document.meta.get("header_from")
    if not isinstance(header_from, str) or not header_from.strip():
        return None

    _, address = email.utils.parseaddr(header_from)
    address = address.strip().lower()
    if not address or "@" not in address:
        return None

    domain = address.rpartition("@")[2].strip()
    return domain or None


async def attribute_sender(session: AsyncSession, document: Document) -> Supplier | None:
    """Attribute an inbound document to an existing supplier by sender domain.

    Returns None if:
    - The document is quarantined.
    - The sender address or domain cannot be parsed.
    - The domain is a free-mail domain (e.g. gmail.com).
    - The domain belongs to the buyer tenant (Membership / AppUser).
    - No supplier contacts match the domain.

    If multiple distinct suppliers match the domain, a ReviewItem of kind
    'sender_mismatch' is enqueued and None is returned.
    """
    if document.status == DocumentStatus.QUARANTINED.value:
        return None

    domain = _extract_domain(document)
    if not domain or domain in _FREE_MAIL_DOMAINS:
        return None

    # Buyer's-own-domain guard: compute tenant member domains from Membership/AppUser
    member_stmt = (
        select(AppUser.email)
        .join(Membership, Membership.user_id == AppUser.id)
        .where(Membership.tenant_id == document.tenant_id)
    )
    member_emails = (await session.execute(member_stmt)).scalars().all()
    buyer_domains = {
        email_addr.rpartition("@")[2].lower() for email_addr in member_emails if "@" in email_addr
    }
    if domain in buyer_domains:
        return None

    # Query distinct supplier_id for SupplierContact rows in this tenant ending with @{domain}
    contact_stmt = select(SupplierContact.supplier_id, SupplierContact.email).where(
        SupplierContact.tenant_id == document.tenant_id,
        SupplierContact.email.like(f"%@{domain}"),
    )
    contact_rows = (await session.execute(contact_stmt)).all()
    distinct_supplier_ids = {
        supplier_id
        for supplier_id, contact_email in contact_rows
        if contact_email.rpartition("@")[2].lower() == domain
    }

    if not distinct_supplier_ids:
        return None

    if len(distinct_supplier_ids) > 1:
        await route_to_review(
            session,
            kind=ReviewKind.SENDER_MISMATCH.value,
            subject_type="document",
            subject_id=document.id,
            reason="ambiguous_domain",
            dedupe_key=f"sender_mismatch:document:{document.id}",
        )
        return None

    supplier_id = next(iter(distinct_supplier_ids))
    supplier = await session.scalar(
        select(Supplier).where(
            Supplier.id == supplier_id,
            Supplier.tenant_id == document.tenant_id,
        )
    )
    return supplier


async def capture_contact(
    session: AsyncSession,
    supplier: Supplier,
    sender: Sender,
    seen_at: datetime,
) -> SupplierContact:
    """Upsert a supplier contact learned from an inbound message.

    Sets source to 'inbound', increments seen_count, updates last_seen_at,
    and preserves existing display name unless null. Writes an audit row only
    when a new contact is inserted.
    """
    address = sender.address.strip().lower()

    # Check if contact already exists for this (tenant_id, supplier_id, email)
    existing_id = await session.scalar(
        select(SupplierContact.id).where(
            SupplierContact.tenant_id == supplier.tenant_id,
            SupplierContact.supplier_id == supplier.id,
            SupplierContact.email == address,
        )
    )
    is_new = existing_id is None

    display_name = (
        sender.display_name.strip() if sender.display_name and sender.display_name.strip() else None
    )

    statement = (
        insert(SupplierContact)
        .values(
            id=uuid7(),
            tenant_id=supplier.tenant_id,
            supplier_id=supplier.id,
            email=address,
            name=display_name,
            source=ContactSource.INBOUND.value,
            last_seen_at=seen_at,
            seen_count=1,
        )
        .on_conflict_do_update(
            index_elements=[
                SupplierContact.tenant_id,
                SupplierContact.supplier_id,
                SupplierContact.email,
            ],
            set_={
                "last_seen_at": seen_at,
                "seen_count": SupplierContact.seen_count + 1,
                "name": func.coalesce(SupplierContact.name, display_name),
            },
        )
        .returning(SupplierContact)
    )

    result = await session.execute(statement)
    contact = result.scalar_one()
    await session.refresh(contact)

    if is_new:
        await audit(
            session,
            action="supplier_contact.captured",
            entity_type="supplier_contact",
            entity_id=contact.id,
            before=None,
            after=cast("dict[str, object]", snapshot(contact)),
        )
        await session.flush()
        await session.refresh(contact)

    return contact


__all__ = ["attribute_sender", "capture_contact"]
