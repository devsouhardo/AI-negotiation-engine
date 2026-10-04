"""Pure supplier recommendation rule tests (issue #267)."""

from decimal import Decimal
from uuid import UUID, uuid4

from app.rules.recommend import (
    Candidate,
    Clause,
    Constraints,
    ReasonCode,
    RecommendPolicy,
    recommend,
)

ITEM_ID = uuid4()
POLICY = RecommendPolicy(min_supplier_score=Decimal("60"))


def _candidate(  # noqa: PLR0913 -- a test builder mirrors the candidate fields
    name: str,
    landed: str,
    *,
    score: str | None = "80",
    confidence: str = "verified",
    constraints: Constraints | None = None,
    supplier_id: UUID | None = None,
) -> Candidate:
    return Candidate(
        supplier_id=supplier_id or uuid4(),
        supplier_name=name,
        landed=Decimal(landed),
        confidence=confidence,
        score=None if score is None else Decimal(score),
        constraints=constraints or Constraints(),
    )


def _codes(result_reasons: object) -> list[str]:
    return [reason.code for reason in result_reasons]  # type: ignore[attr-defined]


def test_lowest_landed_wins() -> None:
    cheap = _candidate("Meridian", "0.488", score="70")
    dear = _candidate("Apex", "0.520", score="90")

    result = recommend(ITEM_ID, [dear, cheap], POLICY)

    assert result.status == "recommended"
    assert result.supplier_id == cheap.supplier_id
    assert _codes(result.reasons)[0] == ReasonCode.LOWEST_LANDED
    assert [alt.supplier_id for alt in result.alternatives] == [dear.supplier_id]
    assert result.blocked_by_constraints == ()


def test_tie_within_1pct_uses_score() -> None:
    lowest = _candidate("Crestline", "0.500", score="65")
    near = _candidate("Meridian", "0.504", score="80")  # 0.8% above the lowest
    outside = _candidate("Apex", "0.506", score="99")  # 1.2% above: not a tie

    result = recommend(ITEM_ID, [lowest, near, outside], POLICY)

    assert result.supplier_id == near.supplier_id
    assert ReasonCode.SCORE_TIEBREAK in _codes(result.reasons)
    assert ReasonCode.LOWEST_LANDED not in _codes(result.reasons)


def test_unverified_excluded() -> None:
    unverified = _candidate("Crestline", "0.470", confidence="unverified")
    low_score = _candidate("Delta", "0.475", score="40")
    meridian = _candidate("Meridian", "0.488")
    apex = _candidate("Apex", "0.520")

    result = recommend(ITEM_ID, [unverified, low_score, meridian, apex], POLICY)

    assert result.supplier_id == meridian.supplier_id
    by_supplier = {reason.supplier_id: reason.code for reason in result.reasons}
    assert by_supplier[unverified.supplier_id] == ReasonCode.EXCLUDED_UNVERIFIED
    assert by_supplier[low_score.supplier_id] == ReasonCode.EXCLUDED_SCORE
    assert unverified.supplier_id not in {alt.supplier_id for alt in result.alternatives}


def test_exclusivity_blocks_with_clause_reason() -> None:
    clause = Clause(
        constraint_id=uuid4(),
        clause_text="Buyer shall purchase all PPE exclusively from Apex.",
        clause_ref="7.1",
    )
    apex = _candidate("Apex", "0.520", constraints=Constraints(exclusivity=clause))
    meridian = _candidate("Meridian", "0.488")

    result = recommend(ITEM_ID, [apex, meridian], POLICY)

    assert result.supplier_id == apex.supplier_id
    assert len(result.blocked_by_constraints) == 1
    blocked = result.blocked_by_constraints[0]
    assert blocked.code == ReasonCode.BLOCKED_EXCLUSIVITY
    assert blocked.supplier_id == meridian.supplier_id
    assert blocked.clause == clause
    assert "exclusively from Apex" in blocked.text
    assert "7.1" in blocked.text


def test_insufficient_data() -> None:
    only = _candidate("Meridian", "0.488")
    unverified = _candidate("Crestline", "0.470", confidence="unverified")

    result = recommend(ITEM_ID, [only, unverified], POLICY)

    assert result.status == "insufficient_data"
    assert result.supplier_id is None
    assert result.alternatives == ()
    assert recommend(ITEM_ID, [], POLICY).status == "insufficient_data"
