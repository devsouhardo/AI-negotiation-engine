"""Parse a stored ``.eml`` into typed facts, unwrapping a forwarded message.

A buyer often forwards a supplier's email instead of the supplier emailing
the tenant's ingest address directly (plan section 9, fallback 2). Outlook
and Gmail "Forward as attachment" embed the original message as a
``message/rfc822`` part; those headers are authenticated. An inline forward
only prints ``From:``/``Date:``/``Sent:`` lines into the visible body, which
any sender can spoof, so those fields are marked unauthenticated and #220
treats them as a mismatch candidate rather than a verified sender. The body
text of the *outer* message never overrides an embedded part's own headers.

``parse_eml`` is pure (stdlib ``email`` only, no I/O, no model calls) so it is
unit-testable against fixtures alone. ``store_parsed`` is the only function
here that touches the database or object storage.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import default as _email_default_policy
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from typing import Literal, NamedTuple, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.db.base import uuid7
from app.integrations.storage import get_storage
from app.jobs.queue import enqueue
from app.models.document import (
    Document,
    DocumentKind,
    DocumentSource,
    DocumentStatus,
    set_status_and_audit,
)
from app.services.audit import audit

_MAX_TEXT_CHARS = 200_000
_MARKER_LINES = 40
_FILENAME_SAFE = re.compile(r"[A-Za-z0-9._-]")
_GMAIL_FORWARD_MARKER = re.compile(r"^-{5,}\s*Forwarded message\s*-{5,}$")
_OUTLOOK_FROM_LINE = re.compile(r"^From:\s*(.+)$")
_OUTLOOK_SENT_OR_DATE_LINE = re.compile(r"^(?:Sent|Date):\s*.+$")

__all__ = [
    "Attachment",
    "ParsedEmail",
    "Sender",
    "parse_eml",
    "store_parsed",
]


class Sender(NamedTuple):
    """A display name and address pulled from a ``From`` header."""

    display_name: str
    address: str


@dataclass(frozen=True)
class Attachment:
    """One decoded attachment, ready to hash and store."""

    filename: str
    mime: str
    content: bytes
    sha256: str


@dataclass(frozen=True)
class ParsedEmail:
    """Typed facts extracted from one raw MIME message."""

    original_from: Sender
    original_date: datetime | None
    original_message_id: str | None
    headers_authenticated: bool
    forwarded_by: Sender | None
    subject: str
    text: str
    attachments: tuple[Attachment, ...]
    forward_kind: Literal["none", "attached", "inline", "nested"]
    in_reply_to: str | None = None
    references: tuple[str, ...] = ()


class _TextExtractor(HTMLParser):
    """Collect the text nodes of an HTML document, dropping every tag."""

    def __init__(self) -> None:
        super().__init__()
        self._chunks: list[str] = []

    def handle_data(self, data: str) -> None:
        self._chunks.append(data)

    def text(self) -> str:
        return "".join(self._chunks)


def _strip_html(html_text: str) -> str:
    parser = _TextExtractor()
    parser.feed(html_text)
    parser.close()
    return re.sub(r"\s+", " ", parser.text()).strip()


def _parse_sender(header: object) -> Sender:
    display_name, address = parseaddr(str(header) if header is not None else "")
    return Sender(display_name=display_name, address=address)


def _parse_date(header: object) -> datetime | None:
    if header is None:
        return None
    try:
        return parsedate_to_datetime(str(header))
    except (TypeError, ValueError):
        return None


def _parse_message_id(header: object) -> str | None:
    if header is None:
        return None
    message_id = str(header).strip()
    return message_id or None


def _parse_references(header: object) -> tuple[str, ...]:
    if header is None:
        return ()
    return tuple(str(header).split())


def _sanitize_filename(filename: str | None, ordinal: int) -> str:
    if not filename:
        return f"attachment-{ordinal}"
    cleaned = "".join(char for char in filename if _FILENAME_SAFE.match(char))
    return cleaned or f"attachment-{ordinal}"


def _extract_text(msg: EmailMessage) -> str:
    """Return the outer message's own visible body: plain text, or stripped HTML.

    Walking depth-first and keeping only the first ``text/plain`` or
    ``text/html`` part found means an attached forward's *outer* note wins
    over the embedded original message's body, matching ``original_from``'s
    own rule that the outer layer never contributes authenticated facts but
    also never gets shadowed by what is nested inside it.
    """

    plain_part: EmailMessage | None = None
    html_part: EmailMessage | None = None
    for part in msg.walk():
        if part.is_multipart():
            continue
        if part.get_content_disposition() == "attachment":
            continue
        content_type = part.get_content_type()
        if content_type == "text/plain" and plain_part is None:
            plain_part = part
        elif content_type == "text/html" and html_part is None:
            html_part = part

    if plain_part is not None:
        text = str(plain_part.get_content())
    elif html_part is not None:
        text = _strip_html(str(html_part.get_content()))
    else:
        text = ""
    return text[:_MAX_TEXT_CHARS]


def _extract_attachments(msg: EmailMessage) -> tuple[Attachment, ...]:
    attachments: list[Attachment] = []
    ordinal = 0
    for part in msg.walk():
        if part.is_multipart():
            continue
        disposition = part.get_content_disposition()
        filename = part.get_filename()
        if disposition != "attachment" and not filename:
            continue
        content = part.get_payload(decode=True)
        if not isinstance(content, bytes):
            continue
        ordinal += 1
        attachments.append(
            Attachment(
                filename=_sanitize_filename(filename, ordinal),
                mime=part.get_content_type(),
                content=content,
                sha256=hashlib.sha256(content).hexdigest(),
            )
        )
    return tuple(attachments)


def _detect_inline_forward(text: str) -> Sender | None:
    """Best-effort, unauthenticated original sender from a printed forward block."""

    lines = text.splitlines()[:_MARKER_LINES]
    for index, line in enumerate(lines):
        stripped = line.strip()
        if _GMAIL_FORWARD_MARKER.match(stripped):
            for candidate in lines[index + 1 : index + 6]:
                match = _OUTLOOK_FROM_LINE.match(candidate.strip())
                if match:
                    display_name, address = parseaddr(match.group(1))
                    return Sender(display_name=display_name, address=address)
            return Sender(display_name="", address="")
        from_match = _OUTLOOK_FROM_LINE.match(stripped)
        if from_match is None:
            continue
        for candidate in lines[index + 1 : index + 5]:
            if _OUTLOOK_SENT_OR_DATE_LINE.match(candidate.strip()):
                display_name, address = parseaddr(from_match.group(1))
                return Sender(display_name=display_name, address=address)
    return None


def parse_eml(raw: bytes) -> ParsedEmail:
    """Parse one raw MIME message into typed facts, unwrapping any forward.

    A ``message/rfc822`` part always wins: its innermost occurrence (walk
    order puts the deepest nesting last) is the original message, and its
    ``From``/``Date``/``Message-ID`` are authenticated. Only when no such
    part exists does an inline forward marker in the visible body get a
    chance, and it is always marked unauthenticated.
    """

    msg = BytesParser(policy=_email_default_policy).parsebytes(raw)
    outer_from = _parse_sender(msg.get("From"))
    subject = str(msg.get("Subject", "") or "")
    text = _extract_text(msg)
    attachments = _extract_attachments(msg)
    # In-Reply-To/References identify what THIS message (the outer one) is
    # replying to; a forward's embedded original message never carries that
    # relationship, so these always come from the outer headers.
    in_reply_to = _parse_message_id(msg.get("In-Reply-To"))
    references = _parse_references(msg.get("References"))

    rfc822_parts = [part for part in msg.walk() if part.get_content_type() == "message/rfc822"]
    if rfc822_parts:
        payload = rfc822_parts[-1].get_payload()
        # message/rfc822's payload is always a one-item list (is_multipart() is why it
        # showed up in the walk above); the ternary is defensive, not expected to trigger.
        embedded = cast("EmailMessage", payload[0] if isinstance(payload, list) else payload)
        return ParsedEmail(
            original_from=_parse_sender(embedded.get("From")),
            original_date=_parse_date(embedded.get("Date")),
            original_message_id=_parse_message_id(embedded.get("Message-ID")),
            headers_authenticated=True,
            forwarded_by=outer_from,
            subject=subject,
            text=text,
            attachments=attachments,
            forward_kind="nested" if len(rfc822_parts) > 1 else "attached",
            in_reply_to=in_reply_to,
            references=references,
        )

    inline_from = _detect_inline_forward(text)
    if inline_from is not None:
        return ParsedEmail(
            original_from=inline_from,
            original_date=None,
            original_message_id=None,
            headers_authenticated=False,
            forwarded_by=outer_from,
            subject=subject,
            text=text,
            attachments=attachments,
            forward_kind="inline",
            in_reply_to=in_reply_to,
            references=references,
        )

    return ParsedEmail(
        original_from=outer_from,
        original_date=_parse_date(msg.get("Date")),
        original_message_id=_parse_message_id(msg.get("Message-ID")),
        headers_authenticated=True,
        forwarded_by=None,
        subject=subject,
        text=text,
        attachments=attachments,
        forward_kind="none",
        in_reply_to=in_reply_to,
        references=references,
    )


def _sender_meta(sender: Sender | None) -> dict[str, str] | None:
    if sender is None:
        return None
    return {"display_name": sender.display_name, "address": sender.address}


async def _find_by_sha256(session: AsyncSession, tenant_id: UUID, sha256: str) -> Document | None:
    existing: Document | None = await session.scalar(
        select(Document).where(Document.tenant_id == tenant_id, Document.sha256 == sha256)
    )
    return existing


async def store_parsed(
    session: AsyncSession, document: Document, parsed: ParsedEmail
) -> list[UUID]:
    """Write ``parsed``'s attachments as child documents and record its facts.

    Each attachment is stored once per distinct ``sha256`` per tenant: the
    existing unique constraint on ``(tenant_id, sha256)`` catches a repeat
    (the same PDF attached to two forwards, or this function re-run on the
    same email) and the already-stored document is linked instead of
    duplicated, which is also what makes a second call idempotent -- no new
    row, no new storage write, no second ``parse_document`` job.
    """

    settings = get_settings()
    storage = get_storage(settings)
    tenant_id = document.tenant_id

    existing_attachment_ids = document.meta.get("attachment_document_ids", [])
    linked_ids = (
        [UUID(cast("str", raw)) for raw in existing_attachment_ids]
        if isinstance(existing_attachment_ids, list)
        else []
    )
    seen = set(linked_ids)

    for attachment in parsed.attachments:
        child_id = uuid7()
        storage_key = f"tenants/{tenant_id}/documents/{child_id}/{attachment.filename}"
        child = Document(
            id=child_id,
            tenant_id=tenant_id,
            storage_key=storage_key,
            filename=attachment.filename,
            mime=attachment.mime,
            size=len(attachment.content),
            sha256=attachment.sha256,
            source=document.source,
            kind=DocumentKind.UNKNOWN.value,
            status=DocumentStatus.RECEIVED.value,
            parent_document_id=document.id,
        )
        try:
            async with session.begin_nested():
                session.add(child)
                await session.flush()
        except IntegrityError:
            existing = await _find_by_sha256(session, tenant_id, attachment.sha256)
            if existing is None:
                raise
            child_id = existing.id
        else:
            await run_in_threadpool(
                storage.put_bytes, storage_key, attachment.content, attachment.mime
            )
            await enqueue(
                session,
                "parse_document",
                {"document_id": str(child_id)},
                idempotency_key=f"parse_document:{child_id}",
                tenant_id=tenant_id,
            )
        if child_id not in seen:
            seen.add(child_id)
            linked_ids.append(child_id)

    document.meta = {
        **document.meta,
        "original_from": _sender_meta(parsed.original_from),
        "original_date": parsed.original_date.isoformat() if parsed.original_date else None,
        "original_message_id": parsed.original_message_id,
        "headers_authenticated": parsed.headers_authenticated,
        "forward_kind": parsed.forward_kind,
        "forwarded_by": _sender_meta(parsed.forwarded_by),
        "attachment_document_ids": [str(child_id) for child_id in linked_ids],
        "text": parsed.text,
        "in_reply_to": parsed.in_reply_to,
        "references": list(parsed.references),
        "subject": parsed.subject,
    }
    if len(parsed.text) >= _MAX_TEXT_CHARS:
        document.meta["text_truncated"] = True

    if document.status == DocumentStatus.RECEIVED.value:
        await set_status_and_audit(session, document, DocumentStatus.PARSED)

    if document.kind == DocumentKind.EMAIL.value or document.source == DocumentSource.EMAIL.value:
        await enqueue(
            session,
            "verify_sender",
            {"document_id": str(document.id)},
            idempotency_key=f"verify_sender:{document.id}",
            tenant_id=tenant_id,
        )

    await audit(
        session,
        action="email.parsed",
        entity_type="document",
        entity_id=document.id,
        after={
            "forward_kind": parsed.forward_kind,
            "headers_authenticated": parsed.headers_authenticated,
            "attachment_count": len(parsed.attachments),
        },
    )
    await session.flush()
    return linked_ids
