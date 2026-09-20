"""Link an inbound email to the negotiation it is a supplier's reply to.

Three strategies are tried in order; the first that finds a negotiation
wins, and an email that matches none of them stays a normal document (golden
rule: no classification of unlinked emails as negotiation replies).
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState

_SUPPLIER_LOOKBACK = timedelta(days=30)


def _sent_message_ids(meta: dict[str, object]) -> list[str]:
    ids: list[str] = []
    in_reply_to = meta.get("in_reply_to")
    if isinstance(in_reply_to, str) and in_reply_to:
        ids.append(in_reply_to)
    references = meta.get("references")
    if isinstance(references, list):
        ids.extend(str(reference) for reference in references if reference)
    return ids


async def _by_message_id(
    session: AsyncSession, tenant_id: UUID, message_ids: list[str]
) -> Negotiation | None:
    if not message_ids:
        return None
    message = await session.scalar(
        select(NegotiationMessage).where(
            NegotiationMessage.tenant_id == tenant_id,
            NegotiationMessage.direction == "out",
            NegotiationMessage.status == "sent",
            NegotiationMessage.message_id.in_(message_ids),
        )
    )
    if message is None:
        return None
    return await session.get(Negotiation, message.negotiation_id)


async def _by_reference_token(
    session: AsyncSession, tenant_id: UUID, subject: str
) -> Negotiation | None:
    if not subject:
        return None
    open_negotiations = (
        await session.scalars(
            select(Negotiation).where(
                Negotiation.tenant_id == tenant_id,
                Negotiation.state == NegotiationState.SENT.value,
            )
        )
    ).all()
    for negotiation in open_negotiations:
        if str(negotiation.id) in subject:
            return negotiation
    return None


async def _by_supplier_open_negotiation(
    session: AsyncSession,
    tenant_id: UUID,
    supplier_id: UUID | None,
    received_at: datetime,
) -> Negotiation | None:
    if supplier_id is None:
        return None
    cutoff = received_at - _SUPPLIER_LOOKBACK
    rows = (
        await session.execute(
            select(Negotiation.id)
            .join(NegotiationMessage, NegotiationMessage.negotiation_id == Negotiation.id)
            .where(
                Negotiation.tenant_id == tenant_id,
                Negotiation.supplier_id == supplier_id,
                Negotiation.state == NegotiationState.SENT.value,
                NegotiationMessage.direction == "out",
                NegotiationMessage.status == "sent",
                NegotiationMessage.sent_at >= cutoff,
            )
            .distinct()
        )
    ).all()
    candidate_ids = {row[0] for row in rows}
    if len(candidate_ids) != 1:
        return None
    return await session.get(Negotiation, next(iter(candidate_ids)))


async def link_reply(session: AsyncSession, document: Document) -> Negotiation | None:
    """Find the negotiation ``document`` (an inbound email) is replying to, if any."""

    tenant_id = document.tenant_id
    meta = document.meta or {}

    negotiation = await _by_message_id(session, tenant_id, _sent_message_ids(meta))
    if negotiation is not None:
        return negotiation

    subject = str(meta.get("subject") or "")
    negotiation = await _by_reference_token(session, tenant_id, subject)
    if negotiation is not None:
        return negotiation

    received_at = document.created_at or datetime.now(UTC)
    return await _by_supplier_open_negotiation(
        session, tenant_id, document.supplier_id, received_at
    )


__all__ = ["link_reply"]
