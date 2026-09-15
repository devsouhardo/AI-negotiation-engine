"""Pure deterministic risk-tier assignment for negotiation actions.

The model may propose an action and draft its message, but it cannot choose
the risk tier.  This module computes the tier from typed action, supplier,
message, and tenant-policy facts without database or model access.
"""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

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


def _spend_over_threshold(supplier: SupplierFacts, policy: PolicyLimits) -> bool:
    """Return whether any 12-month currency spend exceeds the policy limit."""

    return any(amount > policy.spend_high_threshold for amount in supplier.spend_12m.values())


def tier(
    action: RiskAction,
    policy: PolicyLimits,
    supplier: SupplierFacts,
    message: MessageFacts,
) -> RiskAssessment:
    """Assign a risk tier from deterministic facts.

    Critical and high triggers are all retained in the reasons tuple.  A
    model-provided ``ProposedSend.risk_tier`` is intentionally not consulted.
    """

    reasons = list(_is_financial_commitment(action))
    if _concession_above_limit(action, policy):
        reasons.append("concession_above_limit")
    if _spend_over_threshold(supplier, policy):
        reasons.append("supplier_spend_above_threshold")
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


__all__ = ["MessageFacts", "RiskAssessment", "RiskTier", "tier"]
