"""Deterministic buyer-edit and recheck operations on a drafted negotiation message.

No LLM call happens here (#254): the evidence firewall is Python/SQL only, so
a buyer edit or a recheck never asks the model to re-draft anything. Editing
never silently rewrites the buyer's own words either -- only the buyer's own
edit (``apply_edit``) or the review queue's ``remove_claim`` action ever
change ``body``. Claim reconciliation on edit is deterministic: a number in
the new body that matches an existing claim's number keeps that claim, with
its evidence link intact; any other number is left unclaimed, and
``app/services/firewall.py``'s own orphan-number detection blocks it.
"""

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.errors import NotFound
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.review import ReviewItem, ReviewStatus
from app.rules.claim_verify import Claim, ClaimKind, Derivation, FirewallContext
from app.services import evidence as evidence_service
from app.services import firewall
from app.services.audit import Actor, audit, snapshot

__all__ = ["apply_edit", "recheck", "remove_claim"]

_NUMBER_TOKEN = re.compile(r"[-+]?\$?\d[\d,]*(?:\.\d+)?%?")


def _clean_token(token: str) -> str:
    return token.replace("$", "").replace(",", "").replace("%", "").strip()


def _parse_number(token: str) -> Decimal | None:
    try:
        return Decimal(_clean_token(token))
    except InvalidOperation:
        return None


def _claim_from_json(raw: object) -> Claim | None:
    """Rebuild one ``Claim`` from its persisted JSON shape, or ``None`` if malformed.

    Unrecognised or partial data (including claims stored in an older, model
    -produced shape that predates this deterministic path) is dropped rather
    than raised: a claim this module cannot reconstruct verifies nothing, so
    any number it was covering becomes an orphan the firewall blocks -- the
    safe default per golden rule 6, never a crash.
    """

    if not isinstance(raw, dict):
        return None
    try:
        claim_id = UUID(str(raw["id"]))
        number = Decimal(str(raw["number"]))
        text = str(raw["text"])
        evidence_id_raw = raw.get("evidence_id")
        evidence_id = None if evidence_id_raw is None else UUID(str(evidence_id_raw))
        kind = ClaimKind(raw.get("kind", ClaimKind.PRESENT.value))
        derivation_raw = raw.get("derivation")
        derivation: Derivation | None = None
        if isinstance(derivation_raw, dict):
            inputs_raw = derivation_raw.get("inputs")
            if isinstance(inputs_raw, dict):
                derivation = Derivation(
                    op=derivation_raw["op"],
                    inputs={key: Decimal(str(value)) for key, value in inputs_raw.items()},
                    currency=str(derivation_raw.get("currency", "USD")),
                )
        precision_raw = raw.get("precision")
        precision = None if precision_raw is None else int(cast("int", precision_raw))
    except (KeyError, ValueError, InvalidOperation, TypeError):
        return None
    return Claim(
        id=claim_id,
        text=text,
        number=number,
        evidence_id=evidence_id,
        kind=kind,
        derivation=derivation,
        rounded=bool(raw.get("rounded", False)),
        precision=precision,
    )


def _claim_to_json(claim: Claim) -> dict[str, object]:
    return {
        "id": str(claim.id),
        "text": claim.text,
        "number": str(claim.number),
        "evidence_id": None if claim.evidence_id is None else str(claim.evidence_id),
        "kind": claim.kind.value,
        "derivation": None
        if claim.derivation is None
        else {
            "op": claim.derivation.op,
            "inputs": {key: str(value) for key, value in claim.derivation.inputs.items()},
            "currency": claim.derivation.currency,
        },
        "rounded": claim.rounded,
        "precision": claim.precision,
    }


def _stored_claims(message: NegotiationMessage) -> list[Claim]:
    claims = [_claim_from_json(raw) for raw in message.claims or []]
    return [claim for claim in claims if claim is not None]


def _parsed_claims(raw_claims: Sequence[object]) -> list[Claim]:
    claims = [_claim_from_json(raw) for raw in raw_claims]
    return [claim for claim in claims if claim is not None]


def _reconcile(body: str, baseline: list[Claim]) -> list[Claim]:
    """Numbers in ``body`` that match a baseline claim's number keep that claim.

    A number with no match in ``baseline`` gets no claim object at all, so
    ``firewall.check``'s own orphan-number detection blocks it as unclaimed --
    this never invents evidence for a number it cannot account for.
    """

    by_number = {claim.number: claim for claim in baseline}
    kept: dict[UUID, Claim] = {}
    for match in _NUMBER_TOKEN.finditer(body):
        number = _parse_number(match.group())
        if number is None:
            continue
        claim = by_number.get(number)
        if claim is not None:
            kept[claim.id] = claim
    return list(kept.values())


def _remove_sentence(body: str, needle: str) -> str:
    """Strip the sentence containing ``needle`` out of ``body``.

    The sentence boundary is the nearest ``.`` before and after ``needle``:
    good enough for the plain, declarative sentences a drafted ask writes,
    and it never touches any other sentence's text.
    """

    idx = body.find(needle)
    if idx == -1:
        return body
    start = body.rfind(".", 0, idx)
    start = 0 if start == -1 else start + 1
    end = body.find(".", idx + len(needle))
    end = len(body) if end == -1 else end + 1
    return re.sub(r"\s+", " ", body[:start] + body[end:]).strip()


async def _excluded_evidence_ids(
    session: AsyncSession, negotiation: Negotiation
) -> frozenset[UUID]:
    message_evidence = await evidence_service.build_for_message(session, negotiation)
    return frozenset(item.evidence_id for item in message_evidence.excluded)


async def _auto_resolve_review(session: AsyncSession, message: NegotiationMessage) -> None:
    """Resolve the message's open firewall review item once a recheck passes.

    The only place the system resolves a review item on its own (#208's
    human-action design holds everywhere else, including ``remove_claim``
    below, which resolves through the ordinary human ``review.resolve``
    path): a recheck that now passes needs no human to click discard, and
    nothing else ever revisits an already-open firewall item.
    """

    item = await session.scalar(
        select(ReviewItem).where(
            ReviewItem.dedupe_key == f"firewall:{message.id}",
            ReviewItem.status == ReviewStatus.OPEN.value,
        )
    )
    if item is None:
        return
    before = snapshot(item)
    item.status = ReviewStatus.RESOLVED.value
    item.resolution = {"action": "system_recheck_passed"}
    item.resolved_by = None
    item.resolved_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(item)
    await audit(
        session,
        action="review.auto_resolved",
        entity_type="review_item",
        entity_id=item.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(item)),
    )


async def _run_check(  # noqa: PLR0913 -- every keyword is a distinct check-request field
    session: AsyncSession,
    message: NegotiationMessage,
    *,
    body: str,
    claims: list[Claim],
    actor: Actor | None,
    auto_resolve: bool,
    write_body_claims: bool,
) -> NegotiationMessage:
    """Run the firewall against ``body``/``claims`` and persist the verdict.

    ``write_body_claims`` is false for a bare ``recheck``: it must re-verify
    whatever is already stored without touching ``message.claims`` -- a claim
    stored in a shape this module cannot parse (the AI draft path's own
    claims, predating this deterministic one) must survive a recheck intact
    rather than being silently wiped down to the claims this module could
    reconstruct.
    """

    negotiation = await session.get(Negotiation, message.negotiation_id)
    if negotiation is None:
        raise NotFound(f"Negotiation {message.negotiation_id} was not found")
    excluded = await _excluded_evidence_ids(session, negotiation)

    if write_body_claims:
        message.body = body
        message.claims = [_claim_to_json(claim) for claim in claims]
        await session.flush()

    result = await firewall.check(
        session,
        message_text=body,
        claims=claims,
        context=FirewallContext(negotiation_message_id=message.id, excluded_evidence_ids=excluded),
    )
    # firewall.check only ever downgrades status to "blocked"; recovering to
    # "draft" once every claim passes again is this module's job.
    message.status = "draft" if result.ok else "blocked"
    await session.flush()

    if result.ok and auto_resolve:
        await _auto_resolve_review(session, message)

    await audit(
        session,
        action="draft.checked",
        entity_type="negotiation_message",
        entity_id=message.id,
        after=cast("dict[str, object]", {"ok": result.ok}),
        actor=actor,
    )
    await session.refresh(message)
    return message


async def apply_edit(
    session: AsyncSession,
    message: NegotiationMessage,
    body: str,
    claims: list[dict[str, object]] | None,
    actor: Principal,
) -> NegotiationMessage:
    """Apply the buyer's own edit to ``body``, deterministically reconciling claims.

    ``claims`` is the baseline to reconcile the new ``body`` against: the
    message's own currently stored claims when the caller omits it, or the
    caller's own list when given. Either way, only a number that already
    matches one of those claims' numbers keeps it; nothing here invents a
    claim for a number no baseline entry carries.
    """

    baseline = _stored_claims(message) if claims is None else _parsed_claims(claims)
    reconciled = _reconcile(body, baseline)
    return await _run_check(
        session,
        message,
        body=body,
        claims=reconciled,
        actor=actor,
        auto_resolve=True,
        write_body_claims=True,
    )


async def recheck(session: AsyncSession, message: NegotiationMessage) -> NegotiationMessage:
    """Re-run the firewall on the message's current body and claims, no edit."""

    claims = _stored_claims(message)
    return await _run_check(
        session,
        message,
        body=message.body,
        claims=claims,
        actor=None,
        auto_resolve=True,
        write_body_claims=False,
    )


async def remove_claim(
    session: AsyncSession, message: NegotiationMessage, claim_text: str, actor: Principal
) -> NegotiationMessage:
    """Remove one blocked claim's sentence span from ``body``, then recheck.

    Only the ``remove_claim`` review action calls this: besides the buyer's
    own edit, it is the only path allowed to change ``body`` (#254's
    no-silent-rewrite rule). ``claim_text`` matches a checked claim's own
    ``text`` -- for a genuine claim tied to evidence, or for an unclaimed
    number (which has no claim id of its own, only the orphan token text).
    ``auto_resolve`` is off here: the caller is ``review.resolve``, which
    resolves the item itself as the human action it is.
    """

    baseline = _stored_claims(message)
    remaining = [claim for claim in baseline if claim.text != claim_text]
    new_body = _remove_sentence(message.body, claim_text)
    return await _run_check(
        session,
        message,
        body=new_body,
        claims=remaining,
        actor=actor,
        auto_resolve=False,
        write_body_claims=True,
    )
