"""Deterministic recommendations for supplier counteroffers."""

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Literal

from app.rules.policy import (
    PolicyContext,
    PolicyLimits,
    ProposedAsk,
    SupplierFacts,
    evaluate,
)

RecommendationAction = Literal["accept", "ask_again", "escalate"]
_HUNDRED = Decimal("100")
_PCT_PLACE = Decimal("0.1")
_DEFAULT_MINOR_UNIT = Decimal("0.01")
_ROUND_CAP = 3


@dataclass(frozen=True, slots=True)
class Recommendation:
    """A buyer choice proposed from one supplier counteroffer."""

    action: RecommendationAction
    proposed_target: Decimal | None
    reasons: tuple[str, ...]


def currency_minor_unit(currency: str) -> Decimal:
    """Return the Decimal quantum used for a currency's prices."""

    # ISO 4217 currencies with a non-cent minor unit. The common case remains
    # two places, and Decimal keeps the midpoint free of binary rounding.
    if currency.upper() in {
        "BIF",
        "CLP",
        "DJF",
        "GNF",
        "ISK",
        "JPY",
        "KMF",
        "KRW",
        "PYG",
        "RWF",
        "UGX",
        "VND",
        "VUV",
        "XAF",
        "XOF",
        "XPF",
    }:
        return Decimal("1")
    if currency.upper() in {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}:
        return Decimal("0.001")
    return _DEFAULT_MINOR_UNIT


def pct_from_target(price: Decimal, target: Decimal) -> Decimal | None:
    """``price`` against ``target`` as a signed percentage of the target, one place.

    Positive reads "above your target", negative "below"; ``None`` when there
    is no positive target to compare with (#785).
    """

    if target <= 0:
        return None
    return ((price - target) / target * _HUNDRED).quantize(_PCT_PLACE, rounding=ROUND_HALF_EVEN)


def _policy_floor(reference: Decimal, policy: PolicyLimits) -> Decimal:
    """Compute the lowest policy-allowed target for a quote."""

    return reference * (_HUNDRED - policy.max_concession_pct) / _HUNDRED


def _policy_allows_target(  # noqa: PLR0913 -- each value is an independent policy fact
    *,
    target: Decimal,
    reference: Decimal,
    walk_away: Decimal,
    policy: PolicyLimits,
    supplier: SupplierFacts,
    payment_terms_days: int,
) -> bool:
    """Use the shared policy evaluator for every proposed target."""

    return evaluate(
        ProposedAsk(
            target_price=target,
            reference_price=reference,
            payment_terms_days=payment_terms_days,
        ),
        policy,
        supplier,
        PolicyContext(walk_away_price=walk_away),
    ).ok


def reassess(  # noqa: PLR0913, PLR0917 -- public rule signature is the issue contract
    counter: Decimal,
    target: Decimal,
    walk_away: Decimal,
    reference: Decimal,
    policy: PolicyLimits,
    round: int,
    *,
    supplier: SupplierFacts | None = None,
    payment_terms_days: int = 0,
    minor_unit: Decimal = _DEFAULT_MINOR_UNIT,
) -> Recommendation:
    """Recommend accepting, asking again, or escalating a counteroffer.

    This function only recommends an action. It never mutates a negotiation or
    accepts a counter on the buyer's behalf. Any target it returns is checked by
    ``rules.policy.evaluate`` and is guaranteed not to exceed the counter.
    """

    if counter <= target:
        return Recommendation("accept", None, ("counter_at_or_below_target",))
    if counter > walk_away:
        return Recommendation("escalate", None, ("counter_above_walk_away",))
    if round >= _ROUND_CAP:
        return Recommendation("accept", None, ("round_cap_reached",))

    facts = supplier or SupplierFacts(score=policy.min_supplier_score)
    midpoint = ((counter + target) / Decimal("2")).quantize(minor_unit, rounding=ROUND_HALF_UP)
    if midpoint <= counter and _policy_allows_target(
        target=midpoint,
        reference=reference,
        walk_away=walk_away,
        policy=policy,
        supplier=facts,
        payment_terms_days=payment_terms_days,
    ):
        return Recommendation(
            "ask_again",
            midpoint,
            ("counter_between_target_and_walk_away",),
        )

    floor = _policy_floor(reference, policy)
    if floor <= counter and _policy_allows_target(
        target=floor,
        reference=reference,
        walk_away=walk_away,
        policy=policy,
        supplier=facts,
        payment_terms_days=payment_terms_days,
    ):
        return Recommendation(
            "ask_again",
            floor,
            ("midpoint_below_policy_floor",),
        )

    # A policy floor above the supplier's counter cannot be used as a new ask:
    # the hard invariant is no new target above the counter. Recommending an
    # acceptance leaves the buyer in control while avoiding an invalid target.
    return Recommendation(
        "accept",
        None,
        ("no_policy_compliant_target_at_or_below_counter",),
    )


__all__ = [
    "Recommendation",
    "RecommendationAction",
    "currency_minor_unit",
    "pct_from_target",
    "reassess",
]
