"""Link and classify one inbound supplier email as a negotiation reply.

Enqueued by the pipeline for every received email document; documents that
``link_reply`` cannot match to an open negotiation are left untouched (no
classification of unlinked emails as negotiation replies). A linked reply
always moves the negotiation to ``SUPPLIER_RESPONSE`` first; only a
confident, deterministically-checked classification moves it further, to
``ACCEPT``, ``COUNTER`` or ``REJECT``. Anything less goes to human review
rather than being guessed (golden rule 6).
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.classify_reply import classify_reply
from app.ai.prompts.schemas import ReplyClassification
from app.ai.provider import Provider
from app.jobs.registry import job
from app.logging import get_logger
from app.models.document import Document
from app.models.item import CanonicalItem, ItemPack
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewKind
from app.rules.normalize import normalize
from app.rules.reply_checks import CheckResult, check_accept, check_counter, parse_counter_price
from app.rules.types import LineInput, NormalizedPrice, PackInput, Unresolved
from app.services.negotiation_fsm import Event, transition
from app.services.normalization import fx_for_session
from app.services.reply_linking import link_reply
from app.services.review import route_to_review

_CONFIDENCE_THRESHOLD = 0.85
_KIND_EVENT: dict[str, Event] = {
    "accept": Event.CLASSIFY_ACCEPT,
    "counter": Event.CLASSIFY_COUNTER,
    "reject": Event.CLASSIFY_REJECT,
}
# The FSM's ``actor`` has no established system-actor convention yet; the nil
# UUID marks an automated transition with no human principal behind it.
SYSTEM_ACTOR = UUID(int=0)


def _provider(session: AsyncSession) -> Provider:
    """Build the provider used for this job's model call; a test seam."""

    return Provider(session=session)


async def _reference_quote_line(
    session: AsyncSession, negotiation: Negotiation
) -> QuoteLine | None:
    """The supplier's most recent quote line for this negotiation's item."""

    statement: Select[tuple[QuoteLine]] = (
        select(QuoteLine)
        .join(SupplierQuote, SupplierQuote.id == QuoteLine.supplier_quote_id)
        .where(
            SupplierQuote.supplier_id == negotiation.supplier_id,
            QuoteLine.canonical_item_id == negotiation.canonical_item_id,
        )
        .order_by(SupplierQuote.quoted_at.desc(), QuoteLine.created_at.desc())
        .limit(1)
    )
    line = await session.scalar(statement)
    return line


def reply_line(  # noqa: PLR0913 -- every input is a distinct fact
    reference: QuoteLine,
    *,
    base_unit: str,
    price: Decimal,
    currency: str,
    effective_date: date,
    incoterm: str | None,
    tax_included: bool | None,
) -> LineInput:
    """The facts to land a reply's price: the reply's own terms, the reference's pack.

    Only the unit, order quantity and freight come from the reference quote.
    Tax and discounts are never borrowed (#588): a reply that does not state
    its tax treatment stays ``tax_unknown``, a tax-inclusive one has no rate
    to remove, and a discount counts only once a reply restates it. Freight
    is dropped by ``normalize`` when the reply's incoterm already delivers.
    """

    return LineInput(
        quoted_price=price,
        quoted_unit=reference.quoted_unit,
        base_unit=base_unit,
        currency=currency,
        effective_date=effective_date,
        quantity=reference.quantity,
        tax_included=tax_included,
        freight_amount=reference.freight_amount,
        incoterm=incoterm or reference.incoterm,
    )


async def normalize_reply_price(  # noqa: PLR0913, PLR0917 -- every input is a distinct fact
    session: AsyncSession,
    negotiation: Negotiation,
    price: Decimal,
    currency: str,
    effective_date: date,
    incoterm: str | None,
    tax_included: bool | None,
) -> NormalizedPrice | Unresolved:
    """Normalize a reply's price into the negotiation's currency and base unit.

    Reuses the negotiation's most recent reference quote line for the pack
    and freight facts #227's ``normalize`` needs; without one, or with an
    unconfirmed pack or unknown tax treatment, the result is ``Unresolved``.
    """

    reference = await _reference_quote_line(session, negotiation)
    if reference is None:
        return Unresolved(reasons=("no_reference_quote",))
    item = await session.get(CanonicalItem, negotiation.canonical_item_id)
    if item is None:
        return Unresolved(reasons=("no_reference_quote",))

    pack: PackInput | None = None
    if reference.item_pack_id is not None:
        item_pack = await session.get(ItemPack, reference.item_pack_id)
        if item_pack is not None:
            pack = PackInput(units_per_pack=item_pack.units_per_pack, confirmed=item_pack.confirmed)

    line = reply_line(
        reference,
        base_unit=item.base_unit,
        price=price,
        currency=currency,
        effective_date=effective_date,
        incoterm=incoterm,
        tax_included=tax_included,
    )
    fx = await fx_for_session(session, negotiation.currency)
    return normalize(line, pack, fx, negotiation.currency)


def _last_sent_message(negotiation: Negotiation) -> NegotiationMessage | None:
    sent = [
        message
        for message in negotiation.messages
        if message.direction == "out" and message.status == "sent"
    ]
    return sent[-1] if sent else None


async def _last_counter_price(session: AsyncSession, negotiation: Negotiation) -> Decimal | None:
    last = await session.scalar(
        select(NegotiationMessage)
        .where(
            NegotiationMessage.negotiation_id == negotiation.id,
            NegotiationMessage.direction == "in",
        )
        .order_by(NegotiationMessage.created_at.desc())
    )
    while last is not None:
        classification = last.classification or {}
        if classification.get("kind") == "counter":
            raw = classification.get("counter_price")
            if isinstance(raw, str):
                return parse_counter_price(raw)
            return None
        last = await session.scalar(
            select(NegotiationMessage)
            .where(
                NegotiationMessage.negotiation_id == negotiation.id,
                NegotiationMessage.direction == "in",
                NegotiationMessage.created_at < last.created_at,
            )
            .order_by(NegotiationMessage.created_at.desc())
        )
    return None


def _classification_dict(
    classification: ReplyClassification, normalized: Decimal | None
) -> dict[str, object]:
    payload = classification.model_dump(mode="json")
    if normalized is not None:
        payload["counter_price"] = str(normalized)
    return payload


async def _normalize_checked_price(  # noqa: PLR0913, PLR0917 -- every input is a distinct fact
    session: AsyncSession,
    negotiation: Negotiation,
    classification: ReplyClassification,
    effective_date: date,
    result: CheckResult,
    price: Decimal | None,
) -> tuple[CheckResult, Decimal | None]:
    """Land a price that already passed its span/currency check, or fold in why not."""

    if not result.ok or price is None:
        return result, None
    currency = classification.currency or negotiation.currency
    normalized = await normalize_reply_price(
        session,
        negotiation,
        price,
        currency,
        effective_date,
        classification.incoterm,
        classification.tax_included,
    )
    if isinstance(normalized, Unresolved):
        return CheckResult(ok=False, reasons=normalized.reasons), None
    return CheckResult(ok=True, reasons=()), normalized.landed_unit_price


async def _run_checks(
    session: AsyncSession,
    negotiation: Negotiation,
    classification: ReplyClassification,
    effective_date: date,
) -> tuple[CheckResult, Decimal | None]:
    """Deterministically verify the model's classification; return the landed price, if any."""

    price = parse_counter_price(classification.counter_price)

    if classification.kind == "counter":
        currency = classification.currency or negotiation.currency
        fx = await fx_for_session(session, negotiation.currency)
        result = check_counter(
            counter_price=classification.counter_price,
            quoted_span=classification.quoted_span,
            currency=currency,
            negotiation_currency=negotiation.currency,
            fx=fx,
            on_date=effective_date,
        )
        return await _normalize_checked_price(
            session, negotiation, classification, effective_date, result, price
        )

    if classification.kind == "accept":
        last_counter = await _last_counter_price(session, negotiation)
        result = check_accept(
            accepted_price=classification.counter_price,
            quoted_span=classification.quoted_span,
            target_price=negotiation.target_price,
            last_counter_price=last_counter,
        )
        return await _normalize_checked_price(
            session, negotiation, classification, effective_date, result, price
        )

    return CheckResult(ok=True, reasons=()), None


@job("classify_reply")
async def classify_reply_job(session: AsyncSession, payload: dict[str, object]) -> None:
    """Link, classify and (when confident) apply one inbound reply."""

    raw_id = payload.get("document_id")
    if not isinstance(raw_id, str):
        get_logger().error("classify_reply payload has no document_id")
        return
    document = await session.scalar(select(Document).where(Document.id == UUID(raw_id)))
    if document is None:
        get_logger().info("classify_reply skipped; document is gone", document_id=raw_id)
        return

    negotiation = await link_reply(session, document)
    if negotiation is None:
        return

    last_sent = _last_sent_message(negotiation)
    if last_sent is None:
        get_logger().warning(
            "classify_reply skipped; negotiation has no sent message",
            negotiation_id=str(negotiation.id),
        )
        return

    meta = document.meta or {}
    reply_text = str(meta.get("text") or "")

    provider = _provider(session)
    result = await classify_reply(
        provider,
        last_sent_body=last_sent.body,
        reply_body=reply_text,
        subject_id=negotiation.id,
        case=str(document.id),
    )
    classification = result.value

    message = NegotiationMessage.new(
        tenant_id=document.tenant_id,
        negotiation_id=negotiation.id,
        round=negotiation.round,
        direction="in",
        status="received",
        body=reply_text,
        message_id=document.message_id,
        in_reply_to=str(meta.get("in_reply_to") or "") or None,
        document_id=document.id,
        classification=classification.model_dump(mode="json"),
    )
    session.add(message)
    await session.flush()

    negotiation = await transition(
        session, negotiation, Event.RECEIVE, SYSTEM_ACTOR, message=message, document_id=document.id
    )

    original_date = meta.get("original_date")
    effective_date = (
        datetime.fromisoformat(original_date).date()
        if isinstance(original_date, str)
        else (document.created_at or datetime.now(UTC)).date()
    )
    check_result, normalized_price = await _run_checks(
        session, negotiation, classification, effective_date
    )
    low_confidence = classification.confidence < _CONFIDENCE_THRESHOLD or not check_result.ok

    if low_confidence:
        message.classification = {
            **_classification_dict(classification, normalized_price),
            "check_reasons": list(check_result.reasons),
        }
        await route_to_review(
            session,
            kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
            subject_type="negotiation_message",
            subject_id=message.id,
            reason="reply_classification",
        )
        await session.flush()
        return

    event = _KIND_EVENT.get(classification.kind)
    if event is None:  # "other": nothing further to apply, the reply awaits a human
        await session.flush()
        return

    message.classification = _classification_dict(classification, normalized_price)
    await session.flush()
    await transition(session, negotiation, event, SYSTEM_ACTOR, message=message)
    await session.flush()


__all__ = ["classify_reply_job", "normalize_reply_price", "reply_line"]
