"""Risk spend threshold compared in the tenant's base currency (#668)."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.rules.fx import RatePoint
from app.rules.policy import ProposedAsk, SupplierFacts
from app.rules.risk import MessageFacts, SpendObservation, spend_12m_in_base, tier


@dataclass
class _Policy:
    max_concession_pct: Decimal = Decimal("12")
    min_supplier_score: int = 60
    spend_high_threshold: Decimal = Decimal("25000")
    payment_terms_max_days: int = 60
    allow_volume_commitments: bool = False
    allow_contract_changes: bool = False


_ASK = ProposedAsk(
    target_price=Decimal("99"), reference_price=Decimal("100"), payment_terms_days=30
)
_JAN = date(2026, 1, 15)
_JUN = date(2026, 6, 15)


def _rates(currency: str, on_date: date) -> RatePoint | None:
    # Units of currency per EUR on the day: SEK moves between observations.
    table = {
        ("SEK", _JAN): Decimal("10"),
        ("SEK", _JUN): Decimal("12"),
    }
    rate = table.get((currency, on_date))
    return None if rate is None else RatePoint(rate=rate, rate_date=on_date)


def _no_overrides(currency: str, on_date: date) -> None:
    return None


def _reasons(spend: dict[str, Decimal], base: str) -> tuple[str, ...]:
    return tier(
        _ASK,
        _Policy(),
        SupplierFacts(score=80, spend_12m=spend),
        MessageFacts(has_numeric_claims=True, has_ask=True),
        base_currency=base,
    ).reasons


def test_spend_threshold_compares_in_base_currency() -> None:
    # 120,000 SEK and 120,000 SEK at 10 and 12 SEK/EUR: 12,000 + 10,000 EUR.
    observations = [
        SpendObservation(amount=Decimal("120000"), currency="SEK", observed_on=_JAN),
        SpendObservation(amount=Decimal("120000"), currency="SEK", observed_on=_JUN),
    ]
    spend = spend_12m_in_base(observations, "EUR", _rates, _no_overrides)
    assert spend == {"EUR": Decimal("22000.00000000")}
    # The raw 240,000 SEK figure would clear a 25,000 threshold; in EUR it does not.
    assert "supplier_spend_above_threshold" not in _reasons(spend, "EUR")

    over = spend_12m_in_base(
        [*observations, SpendObservation(Decimal("3000.01"), "EUR", _JUN)],
        "EUR",
        _rates,
        _no_overrides,
    )
    assert "supplier_spend_above_threshold" in _reasons(over, "EUR")


def test_unresolved_fx_refuses_with_a_reason() -> None:
    observations = [SpendObservation(Decimal("5"), "JPY", _JAN)]
    spend = spend_12m_in_base(observations, "EUR", _rates, _no_overrides)
    assert spend == {"EUR": Decimal("0"), "JPY": Decimal("5")}
    reasons = _reasons(spend, "EUR")
    assert "supplier_spend_fx_unresolved" in reasons
    assert "supplier_spend_above_threshold" not in reasons


def test_spend_in_a_foreign_currency_is_never_compared_raw() -> None:
    reasons = _reasons({"USD": Decimal("1")}, "SEK")
    assert reasons == ("supplier_spend_fx_unresolved",)
