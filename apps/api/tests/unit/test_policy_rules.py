"""Pure policy-engine rule tests."""

import dataclasses
import json
from dataclasses import dataclass
from decimal import Decimal

from app.rules.policy import (
    PolicyContext,
    ProposedAsk,
    SupplierFacts,
    evaluate,
)


@dataclass
class _Policy:
    """A minimal stand-in for ``NegotiationPolicy``, matching field-for-field."""

    max_concession_pct: Decimal = Decimal("12")
    min_supplier_score: int = 60
    spend_high_threshold: Decimal = Decimal("25000")
    payment_terms_max_days: int = 60
    allow_volume_commitments: bool = False
    allow_contract_changes: bool = False


def test_6_8pct_within_12_ok() -> None:
    ask = ProposedAsk(
        target_price=Decimal("0.455"),
        reference_price=Decimal("0.488"),
        payment_terms_days=30,
    )

    result = evaluate(
        ask, _Policy(max_concession_pct=Decimal("12")), SupplierFacts(score=80), PolicyContext()
    )

    assert result.ok
    assert result.violations == ()


def test_6_8pct_exceeds_5_violation_with_limit_and_actual() -> None:
    ask = ProposedAsk(
        target_price=Decimal("0.455"),
        reference_price=Decimal("0.488"),
        payment_terms_days=30,
    )

    result = evaluate(
        ask, _Policy(max_concession_pct=Decimal("5")), SupplierFacts(score=80), PolicyContext()
    )

    assert not result.ok
    violation = next(v for v in result.violations if v.code == "concession_exceeds_limit")
    assert violation.limit == Decimal("5")
    assert violation.actual == Decimal("6.76")


def test_score_below_min_and_unknown() -> None:
    ask = ProposedAsk(
        target_price=Decimal("100"), reference_price=Decimal("100"), payment_terms_days=30
    )
    policy = _Policy(min_supplier_score=60)

    below = evaluate(ask, policy, SupplierFacts(score=40), PolicyContext())
    unknown = evaluate(ask, policy, SupplierFacts(score=None), PolicyContext())

    assert not below.ok
    assert below.violations[0].code == "supplier_score_below_min"
    assert below.violations[0].limit == 60
    assert below.violations[0].actual == 40

    assert not unknown.ok
    assert unknown.violations[0].code == "supplier_score_unknown"


def test_terms_exceed_max() -> None:
    ask = ProposedAsk(
        target_price=Decimal("100"), reference_price=Decimal("100"), payment_terms_days=90
    )

    result = evaluate(
        ask, _Policy(payment_terms_max_days=60), SupplierFacts(score=80), PolicyContext()
    )

    assert not result.ok
    violation = next(v for v in result.violations if v.code == "terms_exceed_max")
    assert violation.limit == 60
    assert violation.actual == 90


def test_volume_commitment_blocked_when_not_allowed() -> None:
    ask = ProposedAsk(
        target_price=Decimal("100"),
        reference_price=Decimal("100"),
        payment_terms_days=30,
        volume_commitment_units=Decimal("500"),
    )

    blocked = evaluate(
        ask, _Policy(allow_volume_commitments=False), SupplierFacts(score=80), PolicyContext()
    )
    allowed = evaluate(
        ask, _Policy(allow_volume_commitments=True), SupplierFacts(score=80), PolicyContext()
    )

    assert not blocked.ok
    assert any(v.code == "volume_commitment_not_allowed" for v in blocked.violations)
    assert allowed.ok


def test_contract_change_always_blocked() -> None:
    # allow_contract_changes is always False in MVP; a CheckConstraint enforces
    # it at the row level too, but the policy engine must not rely on that.
    ask = ProposedAsk(
        target_price=Decimal("100"),
        reference_price=Decimal("100"),
        payment_terms_days=30,
        contract_change=True,
    )

    result = evaluate(
        ask, _Policy(allow_contract_changes=False), SupplierFacts(score=80), PolicyContext()
    )

    assert not result.ok
    assert any(v.code == "contract_change_not_allowed" for v in result.violations)


def test_all_violations_collected() -> None:
    ask = ProposedAsk(
        target_price=Decimal("95"),
        reference_price=Decimal("100"),
        payment_terms_days=90,
        volume_commitment_units=Decimal("1000"),
        contract_change=True,
    )
    policy = _Policy(
        max_concession_pct=Decimal("2"),
        min_supplier_score=60,
        payment_terms_max_days=60,
        allow_volume_commitments=False,
        allow_contract_changes=False,
    )

    result = evaluate(
        ask, policy, SupplierFacts(score=40), PolicyContext(walk_away_price=Decimal("90"))
    )

    assert not result.ok
    assert {v.code for v in result.violations} == {
        "concession_exceeds_limit",
        "supplier_score_below_min",
        "terms_exceed_max",
        "volume_commitment_not_allowed",
        "contract_change_not_allowed",
        "target_below_walk_away_logic",
    }

    # reference_price_missing is mutually exclusive with concession_exceeds_limit
    # (no reference price means no concession to measure), so it is exercised here.
    missing_reference = evaluate(
        ProposedAsk(target_price=Decimal("95"), reference_price=None, payment_terms_days=30),
        policy,
        SupplierFacts(score=80),
        PolicyContext(),
    )
    assert not missing_reference.ok
    assert missing_reference.violations[0].code == "reference_price_missing"


def test_result_json_roundtrip() -> None:
    ask = ProposedAsk(
        target_price=Decimal("0.455"),
        reference_price=Decimal("0.488"),
        payment_terms_days=30,
    )

    result = evaluate(
        ask, _Policy(max_concession_pct=Decimal("5")), SupplierFacts(score=80), PolicyContext()
    )
    payload = json.loads(json.dumps(dataclasses.asdict(result), default=str))

    assert payload == {
        "ok": False,
        "violations": [
            {
                "code": "concession_exceeds_limit",
                "detail": result.violations[0].detail,
                "limit": "5",
                "actual": "6.76",
            }
        ],
    }
