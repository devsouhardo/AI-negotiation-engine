"""The one typed tool that hands a supplier message toward being sent.

Plan section 7's "Typed Communication Tool", golden rule 3: this is the only
code path that produces anything a supplier will see. APRON registers no
send transport of its own -- the Nylas grant is ``gmail.readonly`` and there
is no Microsoft Entra app -- so ``send_supplier_message`` can only check
every precondition and hand back a ``mailto:`` URL for the buyer's own mail
client. ``scripts/lint/boundaries.py``'s ``SEND_ALLOWED`` is what keeps this
the only module permitted to import a mail send function; no such function
exists yet because there is no transport to call.

``mark_sent`` is the counterpart: the buyer's own confirmation that they
actually sent the draft. It is what actually moves ``NegotiationMessage`` to
``sent`` and satisfies the ``send_recorded`` guard in
``app.services.negotiation_guards``, which is what lets the FSM's ``send``
event fire.

No network call exists here, so there is no timeout or retry path: when a
transport is added, that is the point to add an ``unknown`` attempt state
and a sent-items check before resending (see issue #256).
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, cast
from urllib.parse import quote
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import Conflict, NotFound
from app.models.approval import Approval, ApprovalStatus
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.savings import SavingsEvent, SavingsStage
from app.models.send_attempt import SendAttempt
from app.models.supplier import Supplier
from app.rules.autonomy import Allowed, Denied
from app.services import autonomy, drafts
from app.services import savings as savings_service
from app.services.audit import Actor, audit, snapshot
from app.services.negotiation_fsm import Event, transition
from app.services.negotiation_guards import raise_if_baseline_changed

__all__ = ["SendResult", "email_subject", "mailto_url", "mark_sent", "send_supplier_message"]

_DECIDED_APPROVAL_STATUSES = (ApprovalStatus.APPROVED.value, ApprovalStatus.AUTO.value)


@dataclass(frozen=True, slots=True)
class SendResult:
    """What the tool hands back. ``mode`` stays a field even with one value
    today, so adding a real transport later is not a signature change."""

    mode: Literal["mailto"]
    mailto: str


def _idempotency_key(negotiation: Negotiation) -> str:
    return f"send:{negotiation.id}:{negotiation.round}"


def email_subject(negotiation: Negotiation) -> str:
    """The ask's subject line; it carries the negotiation id so an inbound reply links back.

    The workspace shows it beside To and the body (#785); only this module builds it.

    ``app.services.reply_linking._by_reference_token`` matches a reply by
    looking for ``str(negotiation.id)`` in the inbound subject; this is the
    #232 reference-token convention that write depends on.
    """

    return f"Negotiation ask - ref {negotiation.id}"


def mailto_url(*, to: str, subject: str, body: str) -> str:
    """Build an RFC 6068 ``mailto:`` URL with every value percent-encoded.

    The one encoder for a supplier-facing ``mailto:`` link (golden rule 3):
    ``app/services/rfq.py`` imports this rather than writing a second one.
    """

    query = "&".join(
        f"{name}={quote(value, safe='')}" for name, value in (("subject", subject), ("body", body))
    )
    return f"mailto:{quote(to, safe='@')}?{query}"


async def _message_or_404(session: AsyncSession, message_id: UUID) -> NegotiationMessage:
    message = await session.get(NegotiationMessage, message_id)
    if message is None:
        raise NotFound(f"Negotiation message {message_id} was not found")
    return message


async def _locked_negotiation(session: AsyncSession, negotiation_id: UUID) -> Negotiation:
    negotiation = await session.scalar(
        select(Negotiation)
        .where(Negotiation.id == negotiation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if negotiation is None:
        raise NotFound(f"Negotiation {negotiation_id} was not found")
    return negotiation


async def _existing_attempt(session: AsyncSession, idempotency_key: str) -> SendAttempt | None:
    return cast(
        "SendAttempt | None",
        await session.scalar(
            select(SendAttempt).where(SendAttempt.idempotency_key == idempotency_key)
        ),
    )


async def _to_address(session: AsyncSession, negotiation: Negotiation) -> str:
    supplier = await session.get(Supplier, negotiation.supplier_id)
    if supplier is None or not supplier.contacts:
        return ""
    return supplier.contacts[0].email


def _check_preconditions(
    negotiation: Negotiation,
    message: NegotiationMessage,
    approval: Approval | None,
    autonomy_decision: Allowed | Denied,
) -> None:
    """Every precondition but the firewall, each its own distinct 409 type (issue #256)."""

    if negotiation.state != NegotiationState.WAITING_APPROVAL.value:
        raise Conflict(
            f"Negotiation {negotiation.id} is not ready to send from {negotiation.state}",
            type="state_not_sendable",
            title="Negotiation is not ready to send",
        )
    if approval is None or approval.status not in _DECIDED_APPROVAL_STATUSES:
        raise Conflict(
            f"Message {message.id} has no decided approval",
            type="approval_missing_or_pending",
            title="Approval is missing or pending",
        )
    autonomy.raise_if_denied(autonomy_decision, what=f"sending negotiation {negotiation.id}")


async def _recheck_firewall(session: AsyncSession, message: NegotiationMessage) -> None:
    """Rerun the evidence firewall on the approved body; 409 unless it still passes.

    The stored verdict dates from drafting or submit, so a supplier made
    do-not-cite since, or evidence that changed, would otherwise ride through
    on it (#643). Send only checks: the recheck runs in a savepoint, rolled back
    when it fails, and the message keeps its approved status either way rather
    than becoming an editable draft whose new body nobody approved.
    """

    message_id, status = message.id, message.status
    savepoint = await session.begin_nested()
    verdict = (await drafts.recheck(session, message)).firewall_result or {}
    if verdict.get("ok") is True:
        message.status = status
        await savepoint.commit()
        return
    await savepoint.rollback()
    claims = cast("list[dict[str, object]]", verdict.get("claims", []))
    blocked = [f"{c['reason']}: {c['text']}" for c in claims if c.get("status") != "ok"]
    raise Conflict(
        f"Message {message_id} no longer clears the evidence firewall ({'; '.join(blocked)})",
        type="firewall_not_ok",
        title="Message has not cleared the firewall",
        extensions={"claims": claims},
    )


async def send_supplier_message(
    session: AsyncSession, message_id: UUID, actor: Actor
) -> SendResult:
    """Check every precondition and hand back the buyer's ``mailto:`` draft.

    Idempotent on ``send:<negotiation_id>:<round>``: a repeat call for the
    same round returns the first result without a second effect, even if a
    precondition that held the first time no longer does.

    A refusal is a 409 whose only write is its own ``send_refused`` audit row,
    so the router can answer it without rolling that row back.
    """

    message = await _message_or_404(session, message_id)
    if message.negotiation_id is None:
        raise NotFound(f"Negotiation message {message_id} has no negotiation to send")
    negotiation = await _locked_negotiation(session, message.negotiation_id)
    idempotency_key = _idempotency_key(negotiation)

    existing = await _existing_attempt(session, idempotency_key)
    if existing is not None:
        to = await _to_address(session, negotiation)
        return SendResult(
            mode="mailto",
            mailto=mailto_url(to=to, subject=email_subject(negotiation), body=message.body),
        )

    # The latest request decides: a resubmitted ask carries the rejected or
    # withdrawn approval before the one that counts (#785).
    approval = await session.scalar(
        select(Approval)
        .where(
            Approval.subject_type == "negotiation_message",
            Approval.subject_id == message.id,
        )
        .order_by(Approval.created_at.desc(), Approval.id.desc())
        .limit(1)
    )
    # Level 1 is the ceiling with today's mailto handoff; ``auto_send`` (level
    # 2) exists in the rules but has no transport to act on yet.
    decision = await autonomy.decide(session, negotiation.tenant_id, "send")
    try:
        _check_preconditions(negotiation, message, approval, decision)
        await raise_if_baseline_changed(session, negotiation)
        await _recheck_firewall(session, message)
    except Conflict as refusal:
        await audit(
            session,
            action="negotiation_message.send_refused",
            entity_type="negotiation_message",
            entity_id=message_id,
            after={"type": refusal.type, "detail": refusal.detail},
            actor=actor,
        )
        raise

    to = await _to_address(session, negotiation)
    mailto = mailto_url(to=to, subject=email_subject(negotiation), body=message.body)

    attempt = SendAttempt.new(
        tenant_id=negotiation.tenant_id,
        message_id=message.id,
        idempotency_key=idempotency_key,
        mode="mailto",
        status="drafted",
    )
    try:
        async with session.begin_nested():
            session.add(attempt)
            await session.flush()
    except IntegrityError:
        # A concurrent call for the same round won the insert race; this is
        # the same effect as the idempotency lookup above, just serialised by
        # the unique constraint instead of the earlier SELECT.
        existing = await _existing_attempt(session, idempotency_key)
        if existing is None:
            raise
        return SendResult(mode="mailto", mailto=mailto)

    message.status = "awaiting_manual_send"
    await session.flush()
    await audit(
        session,
        action="negotiation_message.send",
        entity_type="negotiation_message",
        entity_id=message.id,
        after=cast("dict[str, object]", {"mode": "mailto", "send_attempt_id": str(attempt.id)}),
        actor=actor,
    )
    return SendResult(mode="mailto", mailto=mailto)


async def mark_sent(
    session: AsyncSession,
    negotiation: Negotiation,
    actor: Actor,
    *,
    external_message_id: str | None,
) -> tuple[Negotiation, NegotiationMessage]:
    """Record the buyer's confirmation and fire the FSM's ``send`` event."""

    locked = await _locked_negotiation(session, negotiation.id)
    idempotency_key = _idempotency_key(locked)
    attempt = await _existing_attempt(session, idempotency_key)
    if attempt is None:
        raise Conflict(
            f"Negotiation {locked.id} has no prepared send to confirm",
            type="send_not_prepared",
            title="No send prepared",
        )
    message = await _message_or_404(session, attempt.message_id)

    message.status = "sent"
    message.sent_at = datetime.now(UTC)
    if external_message_id is not None:
        message.message_id = external_message_id
    attempt.status = "sent"
    attempt.external_id = external_message_id
    await session.flush()

    updated = await transition(session, locked, Event.SEND, actor, message=message)

    await audit(
        session,
        action="message.sent",
        entity_type="negotiation_message",
        entity_id=message.id,
        after=cast("dict[str, object]", {"mode": "mailto", **snapshot(message)}),
        actor=actor,
    )

    # Only the first round's send moves identified -> asked; a later round's
    # send leaves an already-asked event alone rather than retrying an event
    # the stage machine has no self-loop for (savings_stage.py has none).
    savings_event = await session.scalar(
        select(SavingsEvent).where(
            SavingsEvent.tenant_id == updated.tenant_id,
            SavingsEvent.negotiation_id == updated.id,
        )
    )
    if savings_event is not None and savings_event.status == SavingsStage.IDENTIFIED.value:
        await savings_service.mark_asked(session, updated, actor=actor)

    return updated, message
