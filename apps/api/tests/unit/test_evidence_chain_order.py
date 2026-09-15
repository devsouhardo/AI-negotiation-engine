"""Pure ordering tests for services.evidence.sort_chain: no database involved."""

from datetime import UTC, datetime
from uuid import uuid4

from app.models.evidence import EvidenceRole, EvidenceSourceType
from app.services.evidence import EvidenceItem, sort_chain


def _item(
    role: EvidenceRole,
    *,
    ordinal: int = 0,
    created_at: datetime | None = None,
) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=uuid4(),
        role=role,
        source_type=EvidenceSourceType.DOCUMENT_CHUNK,
        source_id=uuid4(),
        quoted_text="quote",
        page=None,
        document_id=None,
        source_summary={},
        ordinal=ordinal,
        created_at=created_at or datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_roles_sort_baseline_quote_contract_assumption_calc() -> None:
    shuffled = [
        _item(EvidenceRole.CALC),
        _item(EvidenceRole.CONTRACT),
        _item(EvidenceRole.BASELINE),
        _item(EvidenceRole.ASSUMPTION),
        _item(EvidenceRole.QUOTE),
    ]

    ordered = sort_chain(shuffled)

    assert [item.role for item in ordered] == [
        EvidenceRole.BASELINE,
        EvidenceRole.QUOTE,
        EvidenceRole.CONTRACT,
        EvidenceRole.ASSUMPTION,
        EvidenceRole.CALC,
    ]


def test_same_role_sorted_by_ordinal_then_created_at() -> None:
    early = datetime(2026, 1, 1, tzinfo=UTC)
    late = datetime(2026, 1, 2, tzinfo=UTC)
    first_by_ordinal = _item(EvidenceRole.ASSUMPTION, ordinal=0, created_at=late)
    second_by_ordinal = _item(EvidenceRole.ASSUMPTION, ordinal=1, created_at=early)
    tie_break_early = _item(EvidenceRole.ASSUMPTION, ordinal=2, created_at=early)
    tie_break_late = _item(EvidenceRole.ASSUMPTION, ordinal=2, created_at=late)

    ordered = sort_chain([tie_break_late, second_by_ordinal, tie_break_early, first_by_ordinal])

    assert ordered == [first_by_ordinal, second_by_ordinal, tie_break_early, tie_break_late]
