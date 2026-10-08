"""Pure deterministic risk-tier assignment for negotiation actions.

The model may propose an action and draft its message, but it cannot choose
the risk tier.  This module computes the tier from typed action, supplier,
message, and tenant-policy facts without database or model access.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from app.rules.fx import FxUnavailable, OverrideLookup, RateLookup, convert
from app.rules.policy import (
    PolicyLimits,
    ProposedAccept,
    ProposedAsk,
    ProposedSend,
    SupplierFacts,
)


class RiskTier(StrEnum):
    """Approval tier assigned to a supplier-facing action."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class MessageFacts:
    """Typed facts extracted from a proposed supplier-facing message."""

    has_numeric_claims: bool = False
    cites_contract: bool = False
    has_ask: bool = False


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    """The computed tier and every deterministic trigger for that tier."""

    tier: RiskTier
    reasons: tuple[str, ...]


type RiskAction = ProposedAsk | ProposedSend | ProposedAccept

_ZERO = Decimal("0")


def _concession_above_limit(action: RiskAction, policy: PolicyLimits) -> bool:
    """Return whether a price action requests more concession than allowed."""

    if not isinstance(action, (ProposedAsk, ProposedAccept)):
        return False
    price = action.target_price if isinstance(action, ProposedAsk) else action.counter_price
    reference_price = action.reference_price
    if reference_price is None or reference_price <= _ZERO:
        return False
    concession_pct = (reference_price - price) / reference_price * Decimal("100")
    return concession_pct > policy.max_concession_pct


def _is_financial_commitment(action: RiskAction) -> tuple[str, ...]:
    """Return critical triggers carried by the typed action."""

    if not isinstance(action, (ProposedAsk, ProposedAccept)):
        return ()

    reasons: list[str] = []
    if isinstance(action, ProposedAsk):
        if action.contract_change:
            reasons.append("contract_change")
        if action.volume_commitment_units is not None:
            reasons.append("volume_commitment")
    if action.prepayment_terms:
        reasons.append("prepayment_terms")
    if action.purchase_order_creation:
        reasons.append("purchase_order_creation")
    return tuple(reasons)


@dataclass(frozen=True, slots=True)
class SpendObservation:
    """One recorded supplier spend amount, in the currency it was recorded in."""

    amount: Decimal
    currency: str
    observed_on: date


def spend_12m_in_base(
    observations: Iterable[SpendObservation],
    base_currency: str,
    rates: RateLookup,
    overrides: OverrideLookup,
) -> dict[str, Decimal]:
    """Total 12-month spend in ``base_currency``, FX at each observation date.

    Amounts with no resolvable FX stay keyed by their own currency so the risk
    rule refuses to compare them instead of guessing a rate.
    """

    base = base_currency.upper()
    totals: dict[str, Decimal] = {base: _ZERO}
    for observation in observations:
        try:
            converted = convert(
                observation.amount,
                observation.currency,
                base,
                observation.observed_on,
                rates,
                overrides,
            ).amount
        except FxUnavailable:
            currency = observation.currency.upper()
            totals[currency] = totals.get(currency, _ZERO) + observation.amount
            continue
        totals[base] += converted
    return totals


def _spend_reasons(spend_12m: Mapping[str, Decimal], policy: PolicyLimits, base: str) -> list[str]:
    """Compare base-currency spend to the threshold; refuse unconverted amounts."""

    reasons: list[str] = []
    if spend_12m.get(base, _ZERO) > policy.spend_high_threshold:
        reasons.append("supplier_spend_above_threshold")
    if any(currency.upper() != base for currency in spend_12m):
        reasons.append("supplier_spend_fx_unresolved")
    return reasons


def tier(
    action: RiskAction,
    policy: PolicyLimits,
    supplier: SupplierFacts,
    message: MessageFacts,
    *,
    base_currency: str,
) -> RiskAssessment:
    """Assign a risk tier from deterministic facts.

    ``policy.spend_high_threshold`` is in the tenant's ``base_currency``;
    ``supplier.spend_12m`` must already be converted (``spend_12m_in_base``).
    Spend left in any other currency is never compared raw: it raises the
    tier with ``supplier_spend_fx_unresolved``.

    Critical and high triggers are all retained in the reasons tuple.  A
    model-provided ``ProposedSend.risk_tier`` is intentionally not consulted.
    """

    reasons = list(_is_financial_commitment(action))
    if _concession_above_limit(action, policy):
        reasons.append("concession_above_limit")
    reasons.extend(_spend_reasons(supplier.spend_12m, policy, base_currency.upper()))
    if message.cites_contract:
        reasons.append("contract_clause_cited")
    if supplier.strategic:
        reasons.append("strategic_supplier")

    if reasons:
        critical_reasons = {
            "contract_change",
            "volume_commitment",
            "prepayment_terms",
            "purchase_order_creation",
        }
        assigned = (
            RiskTier.CRITICAL
            if any(reason in critical_reasons for reason in reasons)
            else RiskTier.HIGH
        )
        return RiskAssessment(tier=assigned, reasons=tuple(reasons))

    if isinstance(action, ProposedSend) and not message.has_numeric_claims and not message.has_ask:
        return RiskAssessment(
            tier=RiskTier.LOW,
            reasons=("clarification_or_information_request",),
        )

    return RiskAssessment(
        tier=RiskTier.MEDIUM,
        reasons=("ordinary_price_delivery_or_terms_ask",),
    )


__all__ = [
    "MessageFacts",
    "RiskAssessment",
    "RiskTier",
    "SpendObservation",
    "spend_12m_in_base",
    "tier",
]
