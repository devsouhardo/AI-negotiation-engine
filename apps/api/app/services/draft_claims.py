"""Convert structured model claims into the rules-layer firewall shape."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.ai.draft_ask import TARGET_EVIDENCE_ID
from app.ai.prompts.schemas import Claim as DraftClaim
from app.db.base import uuid7
from app.models.evidence import EvidenceRole
from app.rules.claim_verify import Claim, ClaimKind, Derivation
from app.services.evidence import EvidenceItem, MessageEvidence

_CURRENCY_CODE_LENGTH = 3


@dataclass(frozen=True, slots=True)
class ConvertedClaim:
    """A rules claim and the allowed evidence item it should link to."""

    claim: Claim
    evidence: EvidenceItem | None


def _kind(value: str, evidence_label: str) -> ClaimKind:
    if value == "target" and evidence_label == TARGET_EVIDENCE_ID:
        return ClaimKind.TARGET
    if value == "derived":
        return ClaimKind.DERIVED
    return ClaimKind.PRESENT


def _parse_number(value: str) -> Decimal | None:
    try:
        number = Decimal(value.replace("$", "").replace(",", "").replace("%", "").strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _normalized_price(item: EvidenceItem) -> Decimal | None:
    value = item.source_summary.get("normalized_unit_price")
    return value if isinstance(value, Decimal) and value.is_finite() else None


def _currency(item: EvidenceItem) -> str | None:
    value = item.source_summary.get("currency")
    if not isinstance(value, str) or len(value) != _CURRENCY_CODE_LENGTH or not value.isalpha():
        return None
    return value.upper()


def _derivation(drafted: DraftClaim, item: EvidenceItem) -> Derivation | None:
    """Build supported derivation metadata exclusively from typed evidence.

    The model may identify the operation, but it never supplies a monetary
    input, currency, precision, or rounding setting. Today the draft evidence
    chain supports only landed-price recalculation. Baseline evidence maps to
    ``baseline_price``; quote/assumption/calc evidence maps to ``price``.
    """

    if drafted.kind != "derived":
        return None
    if drafted.operation not in (None, "landed_price"):
        return None

    price = _normalized_price(item)
    currency = _currency(item)
    if price is None or currency is None:
        return None

    if item.role is EvidenceRole.BASELINE:
        inputs = {"baseline_price": price}
    elif item.role in {EvidenceRole.QUOTE, EvidenceRole.ASSUMPTION, EvidenceRole.CALC}:
        inputs = {"price": price}
    else:
        return None
    return Derivation(op="landed_price", inputs=inputs, currency=currency)


def convert(claims: list[DraftClaim], evidence: MessageEvidence) -> list[ConvertedClaim]:
    """Convert model claims and resolve their ``E-<uuid>`` evidence labels.

    Claims with no finite numeric value cannot enter the rules layer. They are
    omitted here so the firewall's orphan-number check blocks any number they
    covered, preserving the safe default for malformed model output.
    """

    allowed_by_label = {f"E-{item.evidence_id}": item for item in evidence.allowed}
    evidence_ids_by_label = {f"E-{item.evidence_id}": item.evidence_id for item in evidence.allowed}
    evidence_ids_by_label.update(
        {f"E-{item.evidence_id}": item.evidence_id for item in evidence.excluded}
    )

    converted: list[ConvertedClaim] = []
    for drafted in claims:
        if drafted.number is None:
            continue
        number = _parse_number(drafted.number)
        if number is None:
            continue

        evidence_item = allowed_by_label.get(drafted.evidence_id)
        converted.append(
            ConvertedClaim(
                claim=Claim(
                    id=uuid7(),
                    text=drafted.text,
                    number=number,
                    evidence_id=evidence_ids_by_label.get(drafted.evidence_id),
                    kind=_kind(drafted.kind, drafted.evidence_id),
                    derivation=(
                        None if evidence_item is None else _derivation(drafted, evidence_item)
                    ),
                ),
                evidence=evidence_item,
            )
        )
    return converted


def to_json(claim: Claim) -> dict[str, object]:
    """Serialize a rules claim in the shape ``drafts.recheck`` reconstructs."""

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


__all__ = ["ConvertedClaim", "convert", "to_json"]
