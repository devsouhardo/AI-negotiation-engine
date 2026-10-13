"""Sender verification service and quarantine workflow (issue #220)."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import NotFound
from app.integrations.email_parse import Sender as EmailSender
from app.jobs.queue import enqueue
from app.models.document import Document, DocumentStatus, SupplierMatch, set_status_and_audit
from app.models.review import ReviewKind
from app.models.supplier import Supplier, SupplierContact
from app.rules.sender import Sender, SenderVerdict, _registrable_domain, check_sender
from app.services.audit import audit
from app.services.review import route_to_review
from app.services.supplier_contacts import capture_contact


async def _quarantine_children(
    session: AsyncSession,
    parent_id: UUID,
    tenant_id: UUID,
    reasons: list[str],
    reason_str: str,
) -> None:
    """Recursively quarantine every child document of a quarantined parent."""
    children = (
        await session.scalars(
            select(Document).where(
                Document.parent_document_id == parent_id,
                Document.tenant_id == tenant_id,
            )
        )
    ).all()
    for child in children:
        child.sender_status = "mismatch"
        await set_status_and_audit(session, child, DocumentStatus.QUARANTINED, reason=reason_str)
        await audit(
            session,
            action="document.quarantined",
            entity_type="document",
            entity_id=child.id,
            after={"reasons": reasons},
        )
        await _quarantine_children(session, child.id, tenant_id, reasons, reason_str)


async def verify_document_sender(session: AsyncSession, document_id: UUID) -> SenderVerdict:
    """Load facts, run check_sender, update document status, route to review if mismatched."""
    document = await session.get(Document, document_id)
    if document is None:
        raise NotFound(f"Document {document_id} was not found")

    tenant_id = document.tenant_id

    # Extract sender facts from metadata
    original_from = document.meta.get("original_from")
    if isinstance(original_from, dict):
        display_name = str(original_from.get("display_name") or "")
        address = str(original_from.get("address") or "")
    else:
        display_name = ""
        address = str(document.meta.get("header_from") or "")

    sender = Sender(display_name=display_name, address=address)
    headers_authenticated = bool(document.meta.get("headers_authenticated", False))

    # Load known supplier domains and names for the tenant
    stmt = (
        select(SupplierContact.email, Supplier)
        .join(Supplier, Supplier.id == SupplierContact.supplier_id)
        .where(SupplierContact.tenant_id == tenant_id)
    )
    rows = (await session.execute(stmt)).all()

    known_domains = frozenset(_registrable_domain(email) for email, _ in rows)
    domain_to_supplier: dict[str, Supplier] = {}
    domain_to_supplier_name: dict[str, str] = {}
    for email, supplier in rows:
        dom = _registrable_domain(email)
        domain_to_supplier[dom] = supplier
        domain_to_supplier_name[dom] = supplier.name

    verdict = check_sender(sender, known_domains, headers_authenticated, domain_to_supplier_name)

    if verdict.status == "mismatch":
        document.sender_status = "mismatch"
        reasons_list = list(verdict.reasons)
        reasons_str = ", ".join(verdict.reasons)

        await set_status_and_audit(
            session, document, DocumentStatus.QUARANTINED, reason=reasons_str
        )
        await route_to_review(
            session,
            kind=ReviewKind.SENDER_MISMATCH.value,
            subject_type="document",
            subject_id=document.id,
            reason=reasons_str,
            # The supplier the email claims to be, so Check can name it (#783).
            payload=(
                {"claimed_supplier_id": str(domain_to_supplier[verdict.matched_domain].id)}
                if verdict.matched_domain in domain_to_supplier
                else None
            ),
        )
        await audit(
            session,
            action="document.quarantined",
            entity_type="document",
            entity_id=document.id,
            after={"reasons": reasons_list},
        )
        await _quarantine_children(session, document.id, tenant_id, reasons_list, reasons_str)

    else:
        document.sender_status = verdict.status  # "verified" or "unknown"
        matched_supplier = (
            domain_to_supplier.get(verdict.matched_domain) if verdict.matched_domain else None
        )
        document.supplier_id = matched_supplier.id if matched_supplier else None
        if matched_supplier is not None:
            document.meta = {**document.meta, "supplier_match": SupplierMatch.SENDER_DOMAIN.value}
            await capture_contact(
                session,
                matched_supplier,
                EmailSender(display_name=sender.display_name, address=sender.address),
                datetime.now(UTC),
            )
        # Classification is the pipeline's next stage after sender_check
        # (finish_pipeline_stage); enqueueing it here too classified every email twice (#595).
        await enqueue(
            session,
            "classify_reply",
            {"document_id": str(document.id)},
            idempotency_key=f"classify_reply:{document.id}",
            tenant_id=tenant_id,
        )

    await session.flush()
    return verdict


__all__ = ["verify_document_sender"]
