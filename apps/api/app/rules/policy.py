"""Pure negotiation policy checks: the model proposes, this decides.

Every limit configured on a tenant's ``negotiation_policy`` row is checked
here, in Decimal, never inside a prompt or on the model's say-so. No
database access: every fact a check needs is passed in as plain data, and a
proposed action cannot carry its own exception to a limit.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Protocol

_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
_PCT_PLACES = Decimal("0.01")


class PolicyLimits(Protocol):
    """The subset of a tenant's ``negotiation_policy`` row this engine reads."""

    max_concession_pct: Decimal
    min_supplier_score: int
    spend_high_threshold: Decimal
    payment_terms_max_days: int
    allow_volume_commitments: bool
    allow_contract_changes: bool


@dataclass(frozen=True, slots=True)
class SupplierFacts:
    """The supplier facts the policy engine needs, computed elsewhere.

    ``score`` is the latest supplier score from #215; ``None`` means no
    score has been computed yet, not a perfect or a zero score.  ``strategic``
    and ``spend_12m`` are supplier-profile facts consumed by the risk engine.
    """

    score: Decimal | int | None
    strategic: bool = False
    spend_12m: Mapping[str, Decimal] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PolicyContext:
    """Negotiation facts the policy row and the action itself don't carry."""

    walk_away_price: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ProposedAsk:
    """An outbound price ask the model wants to send."""

    target_price: Decimal
    reference_price: Decimal | None
    payment_terms_days: int
    volume_commitment_units: Decimal | None = None
    contract_change: bool = False
    prepayment_terms: bool = False
    purchase_order_creation: bool = False


@dataclass(frozen=True, slots=True)
class ProposedSend:
    """A drafted message about to be sent at this risk tier."""

    risk_tier: str


@dataclass(frozen=True, slots=True)
class ProposedAccept:
    """Accepting a supplier's counteroffer."""

    counter_price: Decimal
    reference_price: Decimal | None
    terms_days: int
    prepayment_terms: bool = False
    purchase_order_creation: bool = False


type ProposedAction = ProposedAsk | ProposedSend | ProposedAccept


@dataclass(frozen=True, slots=True)
class Violation:
    """One broken limit: enough detail to explain and to audit."""

    code: str
    detail: str
    limit: Decimal | int | None = None
    actual: Decimal | int | None = None


@dataclass(frozen=True, slots=True)
class PolicyResult:
    """The pass/fail verdict for one proposed action.

    JSON-serialisable via ``dataclasses.asdict`` (Decimal fields need
    ``json.dumps(..., default=str)``), for ``approval.policy_result``.
    """

    ok: bool
    violations: tuple[Violation, ...]


def concession_pct(price: Decimal, reference_price: Decimal) -> Decimal:
    """The ask as a percentage below the reference price, two places."""

    return ((reference_price - price) / reference_price * _HUNDRED).quantize(
        _PCT_PLACES, rounding=ROUND_HALF_EVEN
    )


def _score_violations(supplier: SupplierFacts, policy: PolicyLimits) -> list[Violation]:
    if supplier.score is None:
        return [
            Violation(
                code="supplier_score_unknown",
                detail="Supplier has no computed score; policy requires a known score.",
            )
        ]
    if supplier.score < policy.min_supplier_score:
        return [
            Violation(
                code="supplier_score_below_min",
                detail="Supplier score is below the tenant's minimum.",
                limit=policy.min_supplier_score,
                actual=supplier.score,
            )
        ]
    return []


def _price_violations(
    *,
    price: Decimal,
    reference_price: Decimal | None,
    terms_days: int,
    walk_away_price: Decimal | None,
    policy: PolicyLimits,
) -> list[Violation]:
    violations: list[Violation] = []
    if reference_price is None or reference_price <= _ZERO:
        violations.append(
            Violation(
                code="reference_price_missing",
                detail="Concession cannot be computed without the supplier's normalized quote.",
            )
        )
    else:
        pct = concession_pct(price, reference_price)
        if pct > policy.max_concession_pct:
            violations.append(
                Violation(
                    code="concession_exceeds_limit",
                    detail="Requested concession exceeds the tenant's limit.",
                    limit=policy.max_concession_pct,
                    actual=pct,
                )
            )
    if walk_away_price is not None and price > walk_away_price:
        violations.append(
            Violation(
                code="target_below_walk_away_logic",
                detail="Price is above the tenant's walk-away price.",
                limit=walk_away_price,
                actual=price,
            )
        )
    if terms_days > policy.payment_terms_max_days:
        violations.append(
            Violation(
                code="terms_exceed_max",
                detail="Requested payment terms exceed the tenant's maximum.",
                limit=policy.payment_terms_max_days,
                actual=terms_days,
            )
        )
    return violations


def _ask_violations(
    action: ProposedAsk, policy: PolicyLimits, context: PolicyContext
) -> list[Violation]:
    violations = _price_violations(
        price=action.target_price,
        reference_price=action.reference_price,
        terms_days=action.payment_terms_days,
        walk_away_price=context.walk_away_price,
        policy=policy,
    )
    if action.volume_commitment_units is not None and not policy.allow_volume_commitments:
        violations.append(
            Violation(
                code="volume_commitment_not_allowed",
                detail="Tenant policy does not allow volume commitments.",
            )
        )
    if action.contract_change and not policy.allow_contract_changes:
        violations.append(
            Violation(
                code="contract_change_not_allowed",
                detail="Tenant policy does not allow contract changes.",
            )
        )
    return violations


def _accept_violations(
    action: ProposedAccept, policy: PolicyLimits, context: PolicyContext
) -> list[Violation]:
    return _price_violations(
        price=action.counter_price,
        reference_price=action.reference_price,
        terms_days=action.terms_days,
        walk_away_price=context.walk_away_price,
        policy=policy,
    )


def evaluate(
    action: ProposedAction,
    policy: PolicyLimits,
    supplier: SupplierFacts,
    context: PolicyContext,
) -> PolicyResult:
    """Check a proposed action against a tenant's negotiation policy.

    Collects every broken limit rather than stopping at the first: ``ok``
    is true only when the returned ``violations`` tuple is empty.
    """

    violations = _score_violations(supplier, policy)
    if isinstance(action, ProposedAsk):
        violations += _ask_violations(action, policy, context)
    elif isinstance(action, ProposedAccept):
        violations += _accept_violations(action, policy, context)
    return PolicyResult(ok=not violations, violations=tuple(violations))


def evaluate_supplier(policy: PolicyLimits, supplier: SupplierFacts) -> PolicyResult:
    """Check the supplier-score gate without inventing a proposed action."""

    violations = tuple(_score_violations(supplier, policy))
    return PolicyResult(ok=not violations, violations=violations)


__all__ = [
    "PolicyContext",
    "PolicyLimits",
    "PolicyResult",
    "ProposedAccept",
    "ProposedAsk",
    "ProposedSend",
    "SupplierFacts",
    "Violation",
    "concession_pct",
    "evaluate",
    "evaluate_supplier",
]
