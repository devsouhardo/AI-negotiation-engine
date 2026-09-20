"""Golden set: 8 real drafts generated via replayed model cassettes."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from app.ai.draft_ask import allowed_evidence_ids, draft
from app.ai.provider import Provider
from app.models.evidence import EvidenceRole, EvidenceSourceType
from app.models.negotiation import Negotiation
from app.rules.draft_checks import claims_reference_allowed_evidence, numbers_outside_claims
from app.services.evidence import EvidenceItem, MessageEvidence

FIXTURES = Path(__file__).parent / "draft_ask"
CASSETTES = Path(__file__).parent / "cassettes"


_ROLE_SOURCE_TYPE = {
    EvidenceRole.BASELINE: EvidenceSourceType.PRICE_OBSERVATION,
    EvidenceRole.QUOTE: EvidenceSourceType.QUOTE_LINE,
    EvidenceRole.CONTRACT: EvidenceSourceType.CONTRACT_CONSTRAINT,
}


def _source_summary(raw: dict[str, object]) -> dict[str, object]:
    """Real ``Decimal``-typed numeric fields, the only thing ``draft_ask`` trusts."""

    return {key: Decimal(str(value)) for key, value in raw.items()}


def _evidence_item(raw: dict[str, object]) -> EvidenceItem:
    role = EvidenceRole(str(raw["role"]))
    raw_summary = raw.get("source_summary")
    assert isinstance(raw_summary, dict)
    return EvidenceItem(
        evidence_id=UUID(str(raw["evidence_id"])),
        role=role,
        source_type=_ROLE_SOURCE_TYPE.get(role, EvidenceSourceType.DOCUMENT_CHUNK),
        source_id=uuid4(),
        quoted_text=str(raw["quoted_text"]),
        page=None,
        document_id=None,
        source_summary=_source_summary(raw_summary),
        ordinal=0,
        created_at=datetime.now(UTC),
    )


def _negotiation(currency: str) -> Negotiation:
    return Negotiation.new(
        tenant_id=uuid4(),
        supplier_id=uuid4(),
        canonical_item_id=uuid4(),
        owner_user_id=uuid4(),
        currency=currency,
    )


def _cases() -> list[tuple[str, dict[str, object]]]:
    return sorted(
        (path.stem, json.loads(path.read_text(encoding="utf-8")))
        for path in FIXTURES.glob("*.json")
    )


CASES = _cases()


@pytest.mark.asyncio
@pytest.mark.parametrize("name,fixture", CASES, ids=[name for name, _ in CASES])
async def test_golden(name: str, fixture: dict[str, object]) -> None:
    provider = Provider(cassette_dir=CASSETTES)
    raw_evidence = fixture["evidence"]
    assert isinstance(raw_evidence, list)
    allowed = [_evidence_item(item) for item in raw_evidence]
    evidence = MessageEvidence(allowed=allowed, excluded=[])

    result = await draft(
        provider,
        _negotiation(str(fixture["currency"])),
        evidence,
        Decimal(str(fixture["target"])),
        int(str(fixture["round"])),
        str(fixture["buyer_name"]),
        str(fixture["tenant_name"]),
        subject_id=uuid4(),
        case=name,
    )

    drafted = result.value
    assert numbers_outside_claims(drafted.body, drafted.claims) == []
    assert claims_reference_allowed_evidence(drafted.claims, allowed_evidence_ids(evidence)) == []


def test_golden_set_has_eight_cases() -> None:
    assert len(CASES) == 8


__all__: list[str] = []
