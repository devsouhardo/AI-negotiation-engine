"""Pipeline stage handlers and guards (issue #220).

Quarantined documents never reach downstream stages (CLAUDE.md rule 5).
"""

from typing import cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.registry import job
from app.models.document import Document, DocumentStatus
from app.services.sender_verification import verify_document_sender


class QuarantinedDocument(Exception):  # noqa: N818
    """Raised when a stage handler is invoked on a document that is already quarantined."""


async def ensure_not_quarantined(document: Document) -> None:
    """Guard against downstream stages running on a quarantined document."""
    if document.status == DocumentStatus.QUARANTINED.value:
        raise QuarantinedDocument(str(document.id))


@job("verify_sender")
async def verify_sender_job(session: AsyncSession, payload: dict[str, object]) -> None:
    """Run sender verification on one ingested email document."""
    document_id = UUID(cast("str", payload["document_id"]))
    await verify_document_sender(session, document_id)


__all__ = [
    "QuarantinedDocument",
    "ensure_not_quarantined",
    "verify_sender_job",
]
