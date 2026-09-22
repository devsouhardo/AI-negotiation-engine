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
already sitting on the source row reaches a trusted line. Quote evidence is
the direct-quote exception: its line uses only the source row's raw
``quoted_price`` so a ``quoted``/present claim can pass the firewall's
literal source-text check. Other roles use
``app.services.evidence.price_from_summary``, the same field-priority lookup
``app/services/firewall.py`` uses for deterministic derived calculations.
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
_ROLE_LABELS: dict[EvidenceRole, str] = {
    EvidenceRole.BASELINE: "baseline landed unit price",
    EvidenceRole.QUOTE: "supplier quoted unit price",
    EvidenceRole.CONTRACT: "contract price-adjustment cap",
    EvidenceRole.ASSUMPTION: "assumed landed unit price",
    EvidenceRole.CALC: "calculated landed unit price",
}


def _evidence_label(item: EvidenceItem) -> str:
    return f"E-{item.evidence_id}"


def _evidence_number(item: EvidenceItem) -> Decimal | None:
    """The one genuine ``Decimal`` fact ``item`` contributes, if any.

    Quote evidence is shown as a literal supplier quote, so it must use only
    the source row's raw ``quoted_price``. In particular, never fall through
    to a normalized or invoice ``unit_price`` here: those values are derived
    facts and cannot pass a present claim's raw-source verification. All
    other price-bearing roles use the shared priority lookup that the
    firewall's derived recalculation path uses; for a contract item with no
    price field, the price-adjustment cap ``app.services.evidence`` already
    validated into a plain ``Decimal`` at evidence-build time. Anything else
    -- a document chunk backing an assumption or calc item with no numeric
    field of its own -- contributes no trusted line at all, rather than one
    built from its free text.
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


def _format_number(role: EvidenceRole, number: Decimal, currency: str) -> str:
    if role is EvidenceRole.CONTRACT:
        return f"{number * 100}%"
    return f"{number} {currency} per unit"


def _numeric_items(evidence: MessageEvidence) -> list[tuple[EvidenceItem, Decimal]]:
    items = []
    for item in evidence.allowed:
        number = _evidence_number(item)
        if number is not None:
            items.append((item, number))
    return items


def allowed_evidence_ids(evidence: MessageEvidence) -> set[str]:
    """Every id the draft prompt actually lists, including the synthetic target id.

    An allowed evidence item with no extractable numeric fact never gets a
    trusted line (see ``_evidence_number``), so it is never listed here
    either: the model cannot cite an id it was never shown.
    """

    return {_evidence_label(item) for item, _ in _numeric_items(evidence)} | {TARGET_EVIDENCE_ID}


def _evidence_line(item: EvidenceItem, number: Decimal, currency: str) -> str:
    label = _ROLE_LABELS[item.role]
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
    lines = [_evidence_line(item, number, currency) for item, number in _numeric_items(evidence)]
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
