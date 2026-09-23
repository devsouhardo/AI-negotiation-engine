"""Deterministic conversion of model claims into firewall claims."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from app.ai.prompts.schemas import Claim as DraftClaim
from app.models.evidence import EvidenceRole, EvidenceSourceType
from app.services.draft_claims import convert
from app.services.evidence import EvidenceItem, MessageEvidence


def _item(
    role: EvidenceRole,
    *,
    quoted_price: str = "0.550000",
    normalized_unit_price: str | None = "0.488333",
    currency: str = "USD",
) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=uuid4(),
        role=role,
        source_type=EvidenceSourceType.PRICE_OBSERVATION,
        source_id=uuid4(),
        quoted_text=f"{quoted_price} per unit",
        page=None,
        document_id=None,
        source_summary={
            "quoted_price": Decimal(quoted_price),
            "normalized_unit_price": (
                None if normalized_unit_price is None else Decimal(normalized_unit_price)
            ),
            "currency": currency,
        },
        ordinal=0,
        created_at=datetime.now(UTC),
    )


def test_normalized_baseline_builds_landed_derivation() -> None:
    item = _item(EvidenceRole.BASELINE)
    claim = DraftClaim(
        text="The baseline landed price is 0.49 per unit",
        evidence_id=f"E-{item.evidence_id}",
        number="0.49",
        kind="derived",
        operation="landed_price",
    )

    converted = convert([claim], MessageEvidence(allowed=[item], excluded=[]))

    assert len(converted) == 1
    rules_claim = converted[0].claim
    assert rules_claim.kind.value == "derived"
    assert rules_claim.derivation is not None
    assert rules_claim.derivation.op == "landed_price"
    assert rules_claim.derivation.inputs == {"baseline_price": Decimal("0.488333")}
    assert rules_claim.derivation.currency == "USD"


def test_landed_quote_builds_derivation_from_normalized_source_only() -> None:
    item = _item(EvidenceRole.QUOTE)
    claim = DraftClaim(
        text="The landed price is 0.49 per unit",
        evidence_id=f"E-{item.evidence_id}",
        number="0.49",
        kind="derived",
        operation="landed_price",
    )

    converted = convert([claim], MessageEvidence(allowed=[item], excluded=[]))

    derivation = converted[0].claim.derivation
    assert derivation is not None
    assert derivation.inputs == {"price": Decimal("0.488333")}
    assert derivation.currency == "USD"


def test_raw_present_claim_does_not_acquire_derivation() -> None:
    item = _item(EvidenceRole.BASELINE)
    claim = DraftClaim(
        text="The source quote was 0.550000 per unit",
        evidence_id=f"E-{item.evidence_id}",
        number="0.550000",
        kind="quoted",
    )

    converted = convert([claim], MessageEvidence(allowed=[item], excluded=[]))

    assert converted[0].claim.kind.value == "present"
    assert converted[0].claim.derivation is None


def test_derived_claim_without_typed_normalized_value_stays_unverifiable() -> None:
    item = _item(EvidenceRole.QUOTE, normalized_unit_price=None)
    claim = DraftClaim(
        text="The landed price is 0.55 per unit",
        evidence_id=f"E-{item.evidence_id}",
        number="0.55",
        kind="derived",
        operation="landed_price",
    )

    converted = convert([claim], MessageEvidence(allowed=[item], excluded=[]))

    assert converted[0].claim.derivation is None


def test_unsupported_derived_operation_stays_unverifiable() -> None:
    item = _item(EvidenceRole.QUOTE)
    claim = DraftClaim(
        text="The saving is 10.00 USD",
        evidence_id=f"E-{item.evidence_id}",
        number="10.00",
        kind="derived",
        operation="savings",
    )

    converted = convert([claim], MessageEvidence(allowed=[item], excluded=[]))

    assert converted[0].claim.derivation is None


__all__: list[str] = []
