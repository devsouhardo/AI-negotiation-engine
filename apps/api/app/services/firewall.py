"""The evidence firewall: verify every claim in a draft before it can be sent.

Plan section 6 lists six steps; this module implements steps 2 to 5 -- source
verification, recalculation, confidentiality and policy -- plus block to
review. Step 1 (claim extraction) is the prompt's job (#253); step 6 (send)
is ``app/tools/send.py``. Every check here reads database rows through the
caller's tenant-scoped session: the model that produced a claim never gets a
vote on whether that claim is correct.
"""

import dataclasses
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.evidence import EvidenceRole, EvidenceSubjectType
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.review import ReviewKind
from app.models.supplier import Supplier
from app.rules.claim_verify import (
    Claim,
    ClaimKind,
    FirewallContext,
    find_named_suppliers,
    find_orphan_numbers,
    matches_recalculated,
    number_in_source,
    recalculate,
)
from app.services.audit import audit
from app.services.evidence import EvidenceItem, build_chain, price_from_summary
from app.services.review import route_to_review

__all__ = ["CheckedClaim", "ClaimStatus", "FirewallResult", "check"]

_CURRENCY_CODE_LENGTH = 3


class ClaimStatus(StrEnum):
    """The per-claim verdict the firewall reaches."""

    OK = "ok"
    EXCLUDED = "excluded"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class CheckedClaim:
    """One claim after verification, as persisted in ``firewall_result``."""

    text: str
    evidence_id: UUID | None
    status: ClaimStatus
    reason: str | None = None
    source_summary: dict[str, object] | None = None
    recalculated: Decimal | None = None


@dataclass(frozen=True, slots=True)
class FirewallResult:
    """The firewall's verdict on one drafted message."""

    ok: bool
    claims: tuple[CheckedClaim, ...]


def _resolved_derivation(  # noqa: PLR0912 -- supported derivation roles are explicit
    claim: Claim, chain: list[EvidenceItem]
) -> Claim:
    """Overwrite a derived claim's price inputs with values read from its evidence chain.

    ``baseline_price`` and ``price`` are the numbers a false saving hides
    behind, so they always come from the linked evidence, never from
    whatever produced the claim; other inputs (a quantity, say) pass through.
    """

    if claim.derivation is None:
        return claim
    if claim.derivation.op == "landed_price":
        # Landed-price drafts are reconstructed from the one evidence item
        # they cite. This intentionally discards every persisted input and
        # currency value so a recheck can never trust model-shaped JSON.
        matched = next((item for item in chain if item.evidence_id == claim.evidence_id), None)
        if matched is None:
            return dataclasses.replace(
                claim,
                derivation=dataclasses.replace(claim.derivation, inputs={}, currency=""),
            )
        normalized = matched.source_summary.get("normalized_unit_price")
        currency = matched.source_summary.get("currency")
        if not isinstance(normalized, Decimal) or not normalized.is_finite():
            normalized = None
        if (
            not isinstance(currency, str)
            or len(currency) != _CURRENCY_CODE_LENGTH
            or not currency.isalpha()
        ):
            currency = ""
        else:
            currency = currency.upper()
        if matched.role is EvidenceRole.BASELINE and normalized is not None:
            inputs = {"baseline_price": normalized}
        elif (
            matched.role
            in {
                EvidenceRole.QUOTE,
                EvidenceRole.ASSUMPTION,
                EvidenceRole.CALC,
            }
            and normalized is not None
        ):
            inputs = {"price": normalized}
        else:
            inputs = {}
        return dataclasses.replace(
            claim,
            derivation=dataclasses.replace(claim.derivation, inputs=inputs, currency=currency),
        )
    inputs = dict(claim.derivation.inputs)
    for item in chain:
        price = price_from_summary(item.source_summary)
        if price is None:
            continue
        if item.role is EvidenceRole.BASELINE:
            inputs["baseline_price"] = price
        elif item.role is EvidenceRole.QUOTE:
            inputs["price"] = price
    derivation = dataclasses.replace(claim.derivation, inputs=inputs)
    return dataclasses.replace(claim, derivation=derivation)


def _check_present(claim: Claim, matched: EvidenceItem) -> CheckedClaim:
    ok = number_in_source(
        claim.number, matched.quoted_text, rounded=claim.rounded, precision=claim.precision
    )
    return CheckedClaim(
        text=claim.text,
        evidence_id=claim.evidence_id,
        status=ClaimStatus.OK if ok else ClaimStatus.BLOCKED,
        reason=None if ok else "number not in source",
        source_summary=matched.source_summary,
    )


def _check_target(claim: Claim, context: FirewallContext) -> CheckedClaim:
    """Verify a draft's target against the persisted negotiation target.

    A target is a buyer-controlled value already validated and stored on the
    negotiation, rather than a supplier-facing source fact. It therefore has
    no evidence row to link, but it must still be checked against that
    system-of-record value before the draft can pass.
    """

    ok = context.target_price is not None and claim.number == context.target_price
    return CheckedClaim(
        text=claim.text,
        evidence_id=claim.evidence_id,
        status=ClaimStatus.OK if ok else ClaimStatus.BLOCKED,
        reason=None if ok else "target price mismatch",
    )


def _check_derived(
    claim: Claim, matched: EvidenceItem, chain: list[EvidenceItem], context: FirewallContext
) -> CheckedClaim:
    recalculated = recalculate(_resolved_derivation(claim, chain), context)
    if recalculated is None:
        return CheckedClaim(
            text=claim.text,
            evidence_id=claim.evidence_id,
            status=ClaimStatus.BLOCKED,
            reason="no evidence",
        )
    ok = matches_recalculated(claim, recalculated)
    return CheckedClaim(
        text=claim.text,
        evidence_id=claim.evidence_id,
        status=ClaimStatus.OK if ok else ClaimStatus.BLOCKED,
        reason=None if ok else f"recalculated {recalculated} does not match claimed {claim.number}",
        source_summary=matched.source_summary,
        recalculated=recalculated,
    )


async def _check_claim(
    session: AsyncSession, claim: Claim, context: FirewallContext
) -> CheckedClaim:
    if claim.kind is ClaimKind.TARGET:
        return _check_target(claim, context)

    if claim.evidence_id is not None and claim.evidence_id in context.excluded_evidence_ids:
        return CheckedClaim(
            text=claim.text,
            evidence_id=claim.evidence_id,
            status=ClaimStatus.EXCLUDED,
            reason="excluded_evidence",
        )

    chain = await build_chain(session, EvidenceSubjectType.CLAIM, claim.id)
    matched = next((item for item in chain if item.evidence_id == claim.evidence_id), None)
    if claim.evidence_id is None or matched is None:
        return CheckedClaim(
            text=claim.text,
            evidence_id=claim.evidence_id,
            status=ClaimStatus.BLOCKED,
            reason="no evidence",
        )

    if claim.kind is ClaimKind.PRESENT:
        return _check_present(claim, matched)
    return _check_derived(claim, matched, chain, context)


def _decimal_safe(value: object) -> object:
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _decimal_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_decimal_safe(item) for item in value]
    return value


def _result_json(result: FirewallResult) -> dict[str, object]:
    return cast("dict[str, object]", _decimal_safe(dataclasses.asdict(result)))


async def check(
    session: AsyncSession, *, message_text: str, claims: list[Claim], context: FirewallContext
) -> FirewallResult:
    """Verify every claim in a drafted message; block it to review on any failure.

    ``ok`` is true only when every claim is ``ok``: an excluded claim, a
    policy violation, an orphan number (digits or words) in ``message_text``,
    a do-not-cite supplier other than the recipient named in it, or any
    per-claim ``blocked`` all make the message not ok.
    """

    message = await session.get(NegotiationMessage, context.negotiation_message_id)
    negotiation = (
        None if message is None else await session.get(Negotiation, message.negotiation_id)
    )
    if negotiation is not None and context.target_price is None:
        context = dataclasses.replace(context, target_price=negotiation.target_price)

    checked = [await _check_claim(session, claim, context) for claim in claims]

    checked.extend(
        CheckedClaim(
            text=token, evidence_id=None, status=ClaimStatus.BLOCKED, reason="unclaimed number"
        )
        for token in find_orphan_numbers(message_text, [claim.text for claim in claims])
    )

    if negotiation is not None:
        do_not_cite = await session.scalars(
            select(Supplier.name).where(
                Supplier.tenant_id == negotiation.tenant_id,
                Supplier.do_not_cite.is_(True),
                Supplier.id != negotiation.supplier_id,
            )
        )
        checked.extend(
            CheckedClaim(
                text=name,
                evidence_id=None,
                status=ClaimStatus.BLOCKED,
                reason="do-not-cite supplier",
            )
            for name in find_named_suppliers(message_text, do_not_cite)
        )

    ok = all(item.status is ClaimStatus.OK for item in checked)

    policy_result = context.policy_result
    if policy_result is not None and not policy_result.ok:
        ok = False
        checked.extend(
            CheckedClaim(
                text=message_text,
                evidence_id=None,
                status=ClaimStatus.BLOCKED,
                reason=f"policy violation: {violation.code}",
            )
            for violation in policy_result.violations
        )

    result = FirewallResult(ok=ok, claims=tuple(checked))
    result_json = _result_json(result)

    if message is not None:
        message.firewall_result = result_json
        if not ok:
            message.status = "blocked"
        await session.flush()

    if not ok:
        reasons = [item.reason for item in checked if item.reason is not None]
        kind = (
            ReviewKind.FABRICATED_NUMBER
            if any(reason == "no evidence" for reason in reasons)
            else ReviewKind.FIREWALL_BLOCKED
        )
        await route_to_review(
            session,
            kind=kind.value,
            subject_type="negotiation_message",
            subject_id=context.negotiation_message_id,
            reason="; ".join(reasons) or "firewall blocked",
            dedupe_key=f"firewall:{context.negotiation_message_id}",
        )

    await audit(
        session,
        action="firewall.check",
        entity_type="negotiation_message",
        entity_id=context.negotiation_message_id,
        after=result_json,
    )

    return result
