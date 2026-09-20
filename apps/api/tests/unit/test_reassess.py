"""Deterministic recommendations for supplier counteroffers."""

from decimal import Decimal
from uuid import uuid4

from app.models.negotiation_policy import NegotiationPolicy
from app.rules.reassess import reassess


def _policy(*, max_concession_pct: str = "12") -> NegotiationPolicy:
    policy = NegotiationPolicy.new(tenant_id=uuid4())
    policy.max_concession_pct = Decimal(max_concession_pct)
    return policy


def test_counter_below_target_accept() -> None:
    result = reassess(
        Decimal("0.450"),
        Decimal("0.455"),
        Decimal("0.475"),
        Decimal("0.488"),
        _policy(),
        1,
    )

    assert result.action == "accept"
    assert result.proposed_target is None


def test_between_target_and_walkaway_ask_again_midpoint_0_4615_rounds_0_46() -> None:
    result = reassess(
        Decimal("0.468"),
        Decimal("0.455"),
        Decimal("0.475"),
        Decimal("0.488"),
        _policy(),
        1,
    )

    assert result.action == "ask_again"
    assert result.proposed_target == Decimal("0.46")
    assert result.proposed_target <= Decimal("0.468")


def test_above_walkaway_escalate() -> None:
    result = reassess(
        Decimal("0.480"),
        Decimal("0.455"),
        Decimal("0.475"),
        Decimal("0.488"),
        _policy(),
        1,
    )

    assert result.action == "escalate"
    assert result.proposed_target is None


def test_round_cap() -> None:
    result = reassess(
        Decimal("0.468"),
        Decimal("0.455"),
        Decimal("0.475"),
        Decimal("0.488"),
        _policy(),
        3,
    )

    assert result.action == "accept"
    assert result.proposed_target is None


def test_proposed_target_respects_policy_floor() -> None:
    result = reassess(
        Decimal("95"),
        Decimal("85"),
        Decimal("98"),
        Decimal("100"),
        _policy(max_concession_pct="5"),
        1,
    )

    assert result.action == "ask_again"
    assert result.proposed_target == Decimal("95")
    assert result.proposed_target <= Decimal("95")
