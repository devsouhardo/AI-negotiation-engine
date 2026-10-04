"""Pure supplier-score rule tests."""

from decimal import Decimal

from app.rules.supplier_score import ScoreInputs, Weights, score


def test_all_components_perfect_gives_100() -> None:
    result = score(
        ScoreInputs(
            price_ratio=Decimal("1"),
            mismatch_rate=Decimal("0"),
            response_days=Decimal("1"),
            open_contract_breaches=0,
            not_honoured_rate=Decimal("0"),
            expired_quote_rate=Decimal("0"),
        ),
        Weights(),
    )

    assert result.score == 100
    assert result.components == {
        "price": 100,
        "accuracy": 100,
        "responsiveness": 100,
        "compliance": 100,
        "reliability": 100,
        "quote_discipline": 100,
    }


def test_v2_reliability_and_quote_discipline_use_default_weights() -> None:
    result = score(
        ScoreInputs(
            price_ratio=Decimal("1"),
            mismatch_rate=Decimal("0"),
            response_days=Decimal("1"),
            open_contract_breaches=0,
            not_honoured_rate=Decimal("0.5"),
            expired_quote_rate=Decimal("1"),
        )
    )

    assert result.components["reliability"] == 50
    assert result.components["quote_discipline"] == 0
    # (35 + 20 + 15 + 10) * 100 + 15 * 50 + 5 * 0 over 100 points.
    assert result.score == 88


def test_price_component_linear_between_median_and_130pct() -> None:
    result = score(
        ScoreInputs(
            price_ratio=Decimal("1.15"),
            mismatch_rate=None,
            response_days=None,
            open_contract_breaches=None,
        ),
        Weights(),
    )

    assert result.components["price"] == 50
    assert result.score == 50


def test_missing_component_renormalises_weights() -> None:
    result = score(
        ScoreInputs(
            price_ratio=Decimal("1"),
            mismatch_rate=None,
            response_days=Decimal("14"),
            open_contract_breaches=0,
        ),
        Weights(),
    )

    # The 35 + 15 + 10 available points are renormalised to 100%.
    assert result.score == 75
    assert result.components["accuracy"] is None
    assert "accuracy_missing" in result.reasons


def test_all_missing_gives_none() -> None:
    result = score(ScoreInputs(), Weights())

    assert result.score is None
    assert all(value is None for value in result.components.values())
    assert len(result.reasons) == 6


def test_rounding_half_even() -> None:
    result = score(
        ScoreInputs(
            price_ratio=Decimal("1.15"),
            mismatch_rate=None,
            response_days=Decimal("7.88"),
            open_contract_breaches=None,
        ),
        Weights(price=Decimal("1"), responsiveness=Decimal("1")),
    )

    # (50 + 51) / 2 = 50.5, which rounds to the even integer 50.
    assert result.score == 50
