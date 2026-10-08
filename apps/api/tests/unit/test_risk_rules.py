"""Pure risk-tier rule tests."""

from dataclasses import dataclass
from decimal import Decimal

from app.rules.policy import ProposedAsk, ProposedSend, SupplierFacts
from app.rules.risk import MessageFacts, RiskTier, tier


@dataclass
class _Policy:
    """A minimal stand-in for the policy row consumed by the risk engine."""

    max_concession_pct: Decimal = Decimal("12")
    min_supplier_score: int = 60
    spend_high_threshold: Decimal = Decimal("25000")
    payment_terms_max_days: int = 60
    allow_volume_commitments: bool = False
    allow_contract_changes: bool = False


def test_clarification_without_numbers_low() -> None:
    result = tier(
        ProposedSend(risk_tier="critical"),
        _Policy(),
        SupplierFacts(score=80),
        MessageFacts(has_numeric_claims=False, has_ask=False),
        base_currency="USD",
    )

    assert result.tier is RiskTier.LOW
    assert result.reasons == ("clarification_or_information_request",)


def test_price_ask_within_limits_medium() -> None:
    result = tier(
        ProposedAsk(
            target_price=Decimal("0.455"),
            reference_price=Decimal("0.488"),
            payment_terms_days=30,
        ),
        _Policy(),
        SupplierFacts(score=80),
        MessageFacts(has_numeric_claims=True),
        base_currency="USD",
    )

    assert result.tier is RiskTier.MEDIUM
    assert result.reasons == ("ordinary_price_delivery_or_terms_ask",)


def test_strategic_supplier_high() -> None:
    result = tier(
        ProposedAsk(
            target_price=Decimal("0.455"),
            reference_price=Decimal("0.488"),
            payment_terms_days=30,
        ),
        _Policy(),
        SupplierFacts(score=80, strategic=True),
        MessageFacts(has_numeric_claims=True),
        base_currency="USD",
    )

    assert result.tier is RiskTier.HIGH
    assert "strategic_supplier" in result.reasons


def test_contract_clause_cited_high() -> None:
    result = tier(
        ProposedAsk(
            target_price=Decimal("0.865"),
            reference_price=Decimal("0.91"),
            payment_terms_days=30,
        ),
        _Policy(),
        SupplierFacts(score=80),
        MessageFacts(has_numeric_claims=True, cites_contract=True),
        base_currency="USD",
    )

    assert result.tier is RiskTier.HIGH
    assert "contract_clause_cited" in result.reasons


def test_spend_over_threshold_high() -> None:
    result = tier(
        ProposedAsk(
            target_price=Decimal("10"), reference_price=Decimal("10"), payment_terms_days=30
        ),
        _Policy(spend_high_threshold=Decimal("25000")),
        SupplierFacts(score=80, spend_12m={"USD": Decimal("25000.01")}),
        MessageFacts(has_numeric_claims=True),
        base_currency="USD",
    )

    assert result.tier is RiskTier.HIGH
    assert "supplier_spend_above_threshold" in result.reasons


def test_volume_commitment_critical() -> None:
    result = tier(
        ProposedAsk(
            target_price=Decimal("10"),
            reference_price=Decimal("10"),
            payment_terms_days=30,
            volume_commitment_units=Decimal("500"),
        ),
        _Policy(),
        SupplierFacts(score=80),
        MessageFacts(has_numeric_claims=True),
        base_currency="USD",
    )

    assert result.tier is RiskTier.CRITICAL
    assert result.reasons == ("volume_commitment",)


def test_contract_change_critical() -> None:
    result = tier(
        ProposedAsk(
            target_price=Decimal("10"),
            reference_price=Decimal("10"),
            payment_terms_days=30,
            contract_change=True,
        ),
        _Policy(),
        SupplierFacts(score=80),
        MessageFacts(has_numeric_claims=True),
        base_currency="USD",
    )

    assert result.tier is RiskTier.CRITICAL
    assert result.reasons == ("contract_change",)


def test_reasons_listed() -> None:
    result = tier(
        ProposedAsk(
            target_price=Decimal("80"),
            reference_price=Decimal("100"),
            payment_terms_days=30,
            volume_commitment_units=Decimal("500"),
            contract_change=True,
        ),
        _Policy(max_concession_pct=Decimal("5")),
        SupplierFacts(
            score=80,
            strategic=True,
            spend_12m={"USD": Decimal("25000.01"), "EUR": Decimal("1")},
        ),
        MessageFacts(has_numeric_claims=True, cites_contract=True),
        base_currency="USD",
    )

    assert result.tier is RiskTier.CRITICAL
    assert result.reasons == (
        "contract_change",
        "volume_commitment",
        "concession_above_limit",
        "supplier_spend_above_threshold",
        "supplier_spend_fx_unresolved",
        "contract_clause_cited",
        "strategic_supplier",
    )
