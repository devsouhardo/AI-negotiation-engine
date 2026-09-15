"""Tests for deterministic comparison confidence assignment."""

from datetime import date
from decimal import Decimal

from app.rules.compare import Blocked, Comparable
from app.rules.confidence import HARD_ASSUMPTIONS, SOFT_ASSUMPTIONS, Confidence, assess
from app.rules.fx import Converted
from app.rules.normalize import normalize
from app.rules.types import Assumption, LineInput, NormalizedPrice, PackInput


def _assumption(code: str) -> Assumption:
    return Assumption(code=code, detail=f"assumption: {code}")


def _fx_identity(
    amount: Decimal,
    _from_ccy: str,
    _to_ccy: str,
    on_date: date,
) -> Converted:
    return Converted(amount=amount, rate=Decimal("1"), source="identity", rate_date=on_date)


def test_blocked_is_unverified() -> None:
    comparison = Blocked(reasons=("tax_unresolved",))

    assert assess(comparison, evidence_complete=True) is Confidence.UNVERIFIED


def test_no_assumptions_complete_evidence_verified() -> None:
    comparison = Comparable(assumptions=())

    assert assess(comparison, evidence_complete=True) is Confidence.VERIFIED


def test_soft_assumption_probable() -> None:
    for assumption_code in sorted(SOFT_ASSUMPTIONS):
        comparison = Comparable(assumptions=(_assumption(assumption_code),))

        assert assess(comparison, evidence_complete=True) is Confidence.PROBABLE


def test_hard_assumption_unverified() -> None:
    comparison = Comparable(assumptions=(_assumption("pack_unconfirmed"),))

    assert assess(comparison, evidence_complete=True) is Confidence.UNVERIFIED


def test_incomplete_evidence_never_verified() -> None:
    for assumptions in [(), (_assumption("incoterm_inferred_from_history"),)]:
        comparison = Comparable(assumptions=assumptions)

        assert assess(comparison, evidence_complete=False) is Confidence.UNVERIFIED


def test_table_driven_every_assumption_code_classified() -> None:
    result = normalize(
        LineInput(
            quoted_price=Decimal("1"),
            quoted_unit="each",
            base_unit="each",
            currency="USD",
            effective_date=date(2026, 1, 1),
            tax_included=False,
            incoterm="EXW",
        ),
        PackInput(units_per_pack=None, confirmed=True),
        _fx_identity,
        "USD",
    )
    assert isinstance(result, NormalizedPrice)
    produced_codes = {assumption.code for assumption in result.assumptions}
    assert produced_codes <= SOFT_ASSUMPTIONS | HARD_ASSUMPTIONS
    assert not produced_codes & SOFT_ASSUMPTIONS & HARD_ASSUMPTIONS
