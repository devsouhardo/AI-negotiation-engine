"""Draft one supplier-facing negotiation ask from allowed evidence only.

Only this module renders the evidence block the model sees. The walk-away
price has no parameter here at all, so it cannot leak into a prompt by
accident (golden rule 2); excluded evidence (do-not-cite suppliers, policy
limits) never reaches this module because ``evidence.allowed`` already left
it out (#243). The target price is the one number this module invents an
evidence line for, marked ``E-target`` so a claim can cite it without any
real evidence row existing.

Every trusted evidence line is a bare numeric fact plus a code-written label
-- never a source row's own free text. ``EvidenceItem.quoted_text`` and
several ``source_summary`` fields (a supplier's ``supplier_description``, a
contract's ``clause_text``, an invoice line's ``description``) can all
originate outside the tenant, so none of them is ever interpolated into a
``TrustedText`` block: that would smuggle a supplier-authored string into a
block the model is told to trust, exactly the golden-rule-4 hole the
evidence firewall (#242/#243) exists to close. Only a genuine ``Decimal``
already sitting on the source row reaches a trusted line. Quote evidence's
raw value gets a direct-quote label so a ``quoted``/present claim can pass the
firewall's literal source-text check; a second normalized line, when
available, is explicitly labelled landed for a derived claim. Other roles
expose their raw and normalized typed facts under the same distinction, and
the service rebuilds derived inputs from the source summary rather than the
model output.
Every allowed item's ``quoted_text`` is still given to the model, but only
inside an ``UntrustedText`` block, so the prompt's own instructions (never
cite a number from an untrusted block unless a trusted line states it too)
are the only thing standing between that text and a claim.
"""

from decimal import Decimal
from uuid import UUID

from app.ai.prompts import load as load_prompt
from app.ai.prompts.schemas import Draft
from app.ai.provider import Block, Provider, Result, Tier, TrustedText, UntrustedText
from app.models.evidence import EvidenceRole
from app.models.negotiation import Negotiation
from app.services.evidence import EvidenceItem, MessageEvidence, price_from_summary

TARGET_EVIDENCE_ID = "E-target"

# A fixed, code-written phrase per role -- never a source row's own text.
_RAW_ROLE_LABELS: dict[EvidenceRole, str] = {
    EvidenceRole.BASELINE: "baseline quoted unit price",
    EvidenceRole.QUOTE: "supplier quoted unit price",
    EvidenceRole.CONTRACT: "contract price-adjustment cap",
    EvidenceRole.ASSUMPTION: "assumed quoted unit price",
    EvidenceRole.CALC: "calculated quoted unit price",
}
_NORMALIZED_ROLE_LABELS: dict[EvidenceRole, str] = {
    EvidenceRole.BASELINE: "baseline landed unit price",
    EvidenceRole.QUOTE: "supplier landed unit price",
    EvidenceRole.ASSUMPTION: "assumed landed unit price",
    EvidenceRole.CALC: "calculated landed unit price",
}


def _evidence_label(item: EvidenceItem) -> str:
    return f"E-{item.evidence_id}"


def _evidence_number(item: EvidenceItem) -> Decimal | None:
    """A genuine ``Decimal`` fact ``item`` contributes, if any.

    Quote evidence's raw value is selected for the PRESENT line; its
    normalized value, when available, is separately selected for a DERIVED
    line by ``_evidence_facts``. Other price-bearing roles use the shared
    priority lookup; for a contract item with no price field, the
    price-adjustment cap was already validated into a plain ``Decimal`` at
    evidence-build time. Anything else -- a document chunk backing an
    assumption or calc item with no numeric field of its own -- contributes no
    trusted line at all, rather than one built from its free text.
    """

    if item.role is EvidenceRole.QUOTE:
        quoted_price = item.source_summary.get("quoted_price")
        return quoted_price if isinstance(quoted_price, Decimal) else None

    price = price_from_summary(item.source_summary)
    if price is not None:
        return price
    if item.role is EvidenceRole.CONTRACT:
        cap_pct = item.source_summary.get("cap_pct")
        if isinstance(cap_pct, Decimal):
            return cap_pct
    return None


def _evidence_facts(item: EvidenceItem) -> list[tuple[str, Decimal]]:
    """Return the typed facts this evidence item may expose to the model.

    A source may carry both its raw quoted price and a service-computed
    normalized price. They deliberately get separate labels: the former can
    support a PRESENT claim, while the latter can support only a DERIVED claim
    whose inputs are rebuilt by ``draft_claims`` from the source summary.
    """

    if item.role is EvidenceRole.CONTRACT:
        number = _evidence_number(item)
        return [] if number is None else [(_RAW_ROLE_LABELS[item.role], number)]

    raw = item.source_summary.get("quoted_price")
    if not isinstance(raw, Decimal):
        raw = item.source_summary.get("unit_price")
    normalized = item.source_summary.get("normalized_unit_price")
    facts: list[tuple[str, Decimal]] = []
    if isinstance(raw, Decimal):
        facts.append((_RAW_ROLE_LABELS[item.role], raw))
    if isinstance(normalized, Decimal) and normalized != raw:
        facts.append((_NORMALIZED_ROLE_LABELS[item.role], normalized))
    if not facts and isinstance(normalized, Decimal):
        facts.append((_NORMALIZED_ROLE_LABELS[item.role], normalized))
    return facts


def _format_number(role: EvidenceRole, number: Decimal, currency: str) -> str:
    if role is EvidenceRole.CONTRACT:
        return f"{number * 100}%"
    return f"{number} {currency} per unit"


def _numeric_items(evidence: MessageEvidence) -> list[tuple[EvidenceItem, str, Decimal]]:
    items: list[tuple[EvidenceItem, str, Decimal]] = []
    for item in evidence.allowed:
        items.extend((item, label, number) for label, number in _evidence_facts(item))
    return items


def allowed_evidence_ids(evidence: MessageEvidence) -> set[str]:
    """Every id the draft prompt actually lists, including the synthetic target id.

    An allowed evidence item with no extractable numeric fact never gets a
    trusted line (see ``_evidence_facts``), so it is never listed here
    either: the model cannot cite an id it was never shown.
    """

    return {_evidence_label(item) for item, _, _ in _numeric_items(evidence)} | {TARGET_EVIDENCE_ID}


def _evidence_line(item: EvidenceItem, label: str, number: Decimal, currency: str) -> str:
    return f"[{_evidence_label(item)}] {label}: {_format_number(item.role, number, currency)}"


def _target_line(target: Decimal, currency: str) -> str:
    return f"[{TARGET_EVIDENCE_ID}] target price: {target} {currency} per unit"


def _context_block(*, round: int, buyer_name: str, tenant_name: str) -> str:
    return (
        f"Buyer: {buyer_name} at {tenant_name}.\n"
        f"Negotiation round: {round}.\n"
        f"Draft the ask for this round, addressed to the supplier."
    )


def _evidence_block(evidence: MessageEvidence, target: Decimal, currency: str) -> str:
    lines = [
        _evidence_line(item, label, number, currency)
        for item, label, number in _numeric_items(evidence)
    ]
    lines.append(_target_line(target, currency))
    return "Evidence you may cite, each with an id, a description and its exact number:\n" + (
        "\n".join(lines)
    )


def _blocks(  # noqa: PLR0913 -- every prompt input is a distinct rendering fact
    *,
    evidence: MessageEvidence,
    target: Decimal,
    currency: str,
    round: int,
    buyer_name: str,
    tenant_name: str,
) -> list[Block]:
    context = _context_block(round=round, buyer_name=buyer_name, tenant_name=tenant_name)
    blocks: list[Block] = [
        TrustedText(text=context),
        TrustedText(text=_evidence_block(evidence, target, currency)),
    ]
    # The full source record behind every allowed item, for context only.
    # Never a TrustedText block: quoted_text can be a supplier's, a
    # contract's, or a document's own free text, so it is only ever given to
    # the model marked as data the prompt explicitly says not to cite from
    # unless a trusted line above states the same number.
    blocks.extend(
        UntrustedText(text=f"[{_evidence_label(item)}] {item.quoted_text}")
        for item in evidence.allowed
        if item.quoted_text
    )
    return blocks


async def draft(  # noqa: PLR0913, PLR0917 -- gateway call site is fully explicit
    provider: Provider,
    negotiation: Negotiation,
    evidence: MessageEvidence,
    target: Decimal,
    round: int,
    buyer_name: str,
    tenant_name: str,
    *,
    subject_id: UUID,
    tier: Tier = "pro",
    case: str | None = None,
) -> Result[Draft]:
    """Draft one supplier-facing ask citing only ``evidence.allowed`` and ``target``.

    ``subject_id`` is the negotiation message this draft will become, so the
    ``agent_run`` row it writes is traceable to that message, not just the
    negotiation as a whole.
    """

    prompt = load_prompt("draft_ask")
    blocks = _blocks(
        evidence=evidence,
        target=target,
        currency=negotiation.currency,
        round=round,
        buyer_name=buyer_name,
        tenant_name=tenant_name,
    )
    return await provider.complete_structured(
        prompt=prompt,
        schema=Draft,
        user_blocks=blocks,
        subject=("negotiation_message", subject_id),
        tier=tier,
        case=case,
    )


__all__ = ["TARGET_EVIDENCE_ID", "allowed_evidence_ids", "draft"]
