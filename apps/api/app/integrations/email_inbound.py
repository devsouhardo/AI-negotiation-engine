"""Shared inbound-email logic: HMAC verification, tenant resolution, ingestion.

Tenant identity for an inbound email comes only from the ingest key in the
recipient's local part, never from the message's own ``From``, ``Reply-To``
or ``Return-Path`` headers, which a supplier fully controls (golden rule 8).
``ingest_raw_email`` is the one place that dedups, stores and enqueues a raw
message, so the HMAC-authenticated router (#218's Cloudflare worker is its
only production caller) and the Graph-sync pipeline (#221) share one code
path instead of two.
"""

import hashlib
import hmac
import re
from dataclasses import dataclass
from email.parser import BytesParser
from email.policy import default as _email_default_policy
from email.utils import parseaddr
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.db.base import uuid7
from app.db.tenant import with_tenant
from app.integrations.retry import retry_async
from app.integrations.storage import get_storage, is_retryable_storage_error
from app.jobs.queue import enqueue
from app.models.document import Document, DocumentKind, DocumentStatus
from app.models.tenant import Tenant
from app.services.audit import audit
from app.services.settings import lock_region

MAX_EMAIL_BYTES = 26 * 1024 * 1024
_SIGNATURE_PREFIX = "sha256="
_RECIPIENT_LOCAL_PART = re.compile(r"^in\+([A-Za-z0-9_-]{8,64})$", re.IGNORECASE)

IngestSource = Literal["email", "graph", "gmail"]

__all__ = [
    "MAX_EMAIL_BYTES",
    "IngestResult",
    "IngestSource",
    "ingest_raw_email",
    "parse_ingest_key",
    "resolve_tenant_by_ingest_key",
    "verify_signature",
]


@dataclass(frozen=True)
class IngestResult:
    """The outcome of one raw-email ingestion attempt."""

    document_id: UUID
    duplicate: bool


def verify_signature(body: bytes, signature: str, secret: str) -> bool:
    """Check an ``X-Ingest-Signature: sha256=<hex>`` header against ``body``.

    A missing ``sha256=`` prefix is rejected before any comparison; the
    digest itself is always compared with ``hmac.compare_digest``.
    """

    if not signature.startswith(_SIGNATURE_PREFIX):
        return False
    provided = signature[len(_SIGNATURE_PREFIX) :]
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided, expected)


def parse_ingest_key(recipient: str, domain: str) -> str | None:
    """Extract the ingest key from an ``in+<key>@ingest.<domain>`` recipient.

    Uses ``email.utils.parseaddr`` so a display name (``"Attacker" <in+...>``)
    never reaches the pattern match, and returns ``None`` for any recipient
    that fails the local-part shape or does not match ``domain`` exactly.
    This is the only function in this module allowed to resolve a tenant hint
    from an address; nothing here ever looks at ``From``.
    """

    _, address = parseaddr(recipient)
    local_part, _, mail_domain = address.partition("@")
    if not mail_domain or mail_domain.lower() != domain.lower():
        return None
    match = _RECIPIENT_LOCAL_PART.match(local_part)
    if match is None:
        return None
    return match.group(1)


async def resolve_tenant_by_ingest_key(session: AsyncSession, ingest_key: str) -> Tenant | None:
    """Look up the tenant owning ``ingest_key``.

    Runs outside any ``with_tenant`` block: ``tenant`` carries no
    ``tenant_id`` of its own, since it is the table tenant identity is
    resolved from. Opens and closes its own transaction so the session is
    left clean for ``ingest_raw_email``'s own ``with_tenant`` block, which
    requires no transaction already begun.
    """

    async with session.begin():
        tenant: Tenant | None = await session.scalar(
            select(Tenant).where(Tenant.ingest_key == ingest_key)
        )
        return tenant


def _parse_message_id(raw: bytes) -> tuple[str, bool]:
    """Return ``(message_id, was_missing)`` for one raw MIME message.

    Only the ``Message-ID`` header is read here; #219 owns unwrapping a
    forwarded message's original headers, so a missing header always falls
    back to a content-derived surrogate rather than looking any deeper.
    """

    parsed = BytesParser(policy=_email_default_policy).parsebytes(raw, headersonly=True)
    header = parsed.get("Message-ID")
    if header is not None:
        message_id = str(header).strip()
        if message_id:
            return message_id, False
    return f"sha256:{hashlib.sha256(raw).hexdigest()}", True


async def _find_by_message_id(
    session: AsyncSession, tenant_id: UUID, message_id: str
) -> Document | None:
    document: Document | None = await session.scalar(
        select(Document).where(
            Document.tenant_id == tenant_id,
            Document.message_id == message_id,
        )
    )
    return document


async def ingest_raw_email(
    session: AsyncSession,
    tenant: Tenant,
    recipient: str,
    raw: bytes,
    source: IngestSource,
) -> IngestResult:
    """Deduplicate, store and enqueue processing for one raw email.

    Opens its own ``with_tenant`` block using ``tenant`` as already resolved
    by the caller: this function never re-derives tenant identity from the
    message itself, only records ``recipient`` and the visible ``From`` as
    informational metadata.
    """

    parsed = BytesParser(policy=_email_default_policy).parsebytes(raw, headersonly=True)
    header_from = str(parsed.get("From", ""))
    subject = str(parsed.get("Subject", ""))
    message_id, message_id_missing = _parse_message_id(raw)

    settings = get_settings()
    storage = get_storage(settings)

    async with with_tenant(session, tenant.id) as scoped:
        existing = await _find_by_message_id(scoped, tenant.id, message_id)
        if existing is not None:
            return IngestResult(document_id=existing.id, duplicate=True)

        sha256 = hashlib.sha256(raw).hexdigest()
        document_id = uuid7()
        storage_key = f"tenants/{tenant.id}/email/{document_id}.eml"
        meta: dict[str, object] = {
            "recipient": recipient,
            "header_from": header_from,
            "subject": subject,
        }
        if message_id_missing:
            meta["message_id_missing"] = True

        document = Document(
            id=document_id,
            tenant_id=tenant.id,
            storage_key=storage_key,
            filename=f"{message_id}.eml",
            mime="message/rfc822",
            size=len(raw),
            sha256=sha256,
            source=source,
            kind=DocumentKind.EMAIL.value,
            status=DocumentStatus.RECEIVED.value,
            message_id=message_id,
            meta=meta,
        )
        try:
            async with scoped.begin_nested():
                scoped.add(document)
                await scoped.flush()
        except IntegrityError:
            existing = await _find_by_message_id(scoped, tenant.id, message_id)
            if existing is None:
                raise
            return IngestResult(document_id=existing.id, duplicate=True)
        await lock_region(scoped, tenant.id)

        async def _put() -> None:
            await run_in_threadpool(storage.put_bytes, storage_key, raw, "message/rfc822")

        await retry_async(
            _put,
            retry_on=is_retryable_storage_error,
            session=scoped,
            service="storage.put_bytes",
        )

        await audit(
            scoped,
            action="email.ingested",
            entity_type="document",
            entity_id=document.id,
        )
        await enqueue(
            scoped,
            "parse_document",
            {"document_id": str(document.id)},
            idempotency_key=f"parse_document:{document.id}",
            tenant_id=tenant.id,
        )
        await scoped.flush()
        return IngestResult(document_id=document.id, duplicate=False)
