"""Convert structured model claims into the rules-layer firewall shape."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.ai.draft_ask import TARGET_EVIDENCE_ID
from app.ai.prompts.schemas import Claim as DraftClaim
from app.db.base import uuid7
from app.rules.claim_verify import Claim, ClaimKind
from app.services.evidence import EvidenceItem, MessageEvidence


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

        converted.append(
            ConvertedClaim(
                claim=Claim(
                    id=uuid7(),
                    text=drafted.text,
                    number=number,
                    evidence_id=evidence_ids_by_label.get(drafted.evidence_id),
                    kind=_kind(drafted.kind, drafted.evidence_id),
                ),
                evidence=allowed_by_label.get(drafted.evidence_id),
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
