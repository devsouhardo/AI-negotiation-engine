"""Pure detection of cheaper quote opportunities.

This rule deliberately consumes the comparison result supplied by its caller.
It does not normalize prices or decide whether the baseline and alternative
are comparable.  A blocked or unverified input can therefore only become a
review item, never a savings opportunity.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from uuid import UUID

from app.rules.baseline import Baseline, NoBaseline
from app.rules.compare import Blocked, Comparable
from app.rules.display import price
from app.rules.savings import format_money, format_quantity, identified

type CandidateConfidence = Literal["verified", "probable", "unverified"]
type ProposalConfidence = Literal["verified", "probable"]


@dataclass(frozen=True, slots=True)
class QuoteCandidate:
    """A normalized quote line and its already-computed comparison result."""

    quote_line_id: UUID
    supplier_id: UUID
    supplier_quote_id: UUID
    landed_unit_price: Decimal | None
    currency: str
    confidence: CandidateConfidence
    comparison: Comparable | Blocked
    assumptions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OpportunityProposal:
    """A deterministic proposal to use a cheaper quote line."""

    kind: Literal["cheaper_quote"]
    supplier_id: UUID
    alternative_type: Literal["quote_line"]
    alternative_id: UUID
    baseline_observation_id: UUID
    baseline_price: Decimal
    alternative_price: Decimal
    delta_per_unit: Decimal
    delta_pct: Decimal
    annual_volume: Decimal
    identified_savings: Decimal
    currency: str
    confidence: ProposalConfidence
    assumptions: tuple[str, ...]
    needs_review: bool
    calc_text: str


@dataclass(frozen=True, slots=True)
class BlockedCandidate:
    """A candidate requiring review instead of an opportunity proposal."""

    quote_line_id: UUID
    supplier_id: UUID
    reasons: tuple[str, ...]
    review_kind: str


@dataclass(frozen=True, slots=True)
class DetectResult:
    """All opportunities and review items found in one detector run."""

    proposals: tuple[OpportunityProposal, ...]
    blocked: tuple[BlockedCandidate, ...]


_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
_PACK_REVIEW_REASONS = frozenset({"unresolved_pack", "unexplained_ratio"})
_REVIEW_KIND_BY_REASON = {
    "unresolved_tax": "unresolved_tax",
    "missing_fx": "missing_fx",
}


def _reason_text(reason: str) -> str:
    """Get a stable string from a comparison reason or a string reason."""

    value = getattr(reason, "value", reason)
    if not isinstance(value, str):
        raise TypeError("comparison reasons must be strings")
    return value


def _review_kind(reasons: tuple[str, ...]) -> str:
    """Map the first comparison blocker to the review queue's kind."""

    if reasons and reasons[0] in _PACK_REVIEW_REASONS:
        return "pack_mismatch"
    if reasons:
        return _REVIEW_KIND_BY_REASON.get(reasons[0], "comparison_blocked")
    return "comparison_blocked"


def _blocked(
    candidate: QuoteCandidate,
    reasons: tuple[str, ...],
    *,
    review_kind: str | None = None,
) -> BlockedCandidate:
    return BlockedCandidate(
        quote_line_id=candidate.quote_line_id,
        supplier_id=candidate.supplier_id,
        reasons=reasons,
        review_kind=_review_kind(reasons) if review_kind is None else review_kind,
    )


def _union_assumptions(candidate: QuoteCandidate, baseline: Baseline) -> tuple[str, ...]:
    """Combine assumptions in input order without duplicate labels."""

    assumptions: list[str] = []
    for assumption in (*candidate.assumptions, *baseline.assumptions):
        if assumption not in assumptions:
            assumptions.append(assumption)
    return tuple(assumptions)


def _no_baseline_result(candidates: Sequence[QuoteCandidate]) -> DetectResult:
    blocked = tuple(
        _blocked(candidate, ("no_baseline",), review_kind="no_baseline") for candidate in candidates
    )
    return DetectResult(proposals=(), blocked=blocked)


def detect(
    baseline: Baseline | NoBaseline,
    candidates: Sequence[QuoteCandidate],
    *,
    annual_volume: Decimal,
    min_delta_pct: Decimal = Decimal("2"),
) -> DetectResult:
    """Return qualifying cheaper quotes and route unsafe inputs to review.

    ``comparison`` is intentionally only inspected for its result type.  The
    comparison engine owns all blocking decisions; this detector owns only
    the tenant savings threshold and confidence gate.
    """

    if min_delta_pct < _ZERO:
        raise ValueError("min_delta_pct must not be negative")

    if isinstance(baseline, NoBaseline):
        return _no_baseline_result(candidates)

    proposals: list[OpportunityProposal] = []
    blocked: list[BlockedCandidate] = []

    for candidate in candidates:
        if candidate.currency.upper() != baseline.currency.upper():
            raise ValueError("candidate currency differs from baseline currency")

        if isinstance(candidate.comparison, Blocked):
            reasons = tuple(_reason_text(reason) for reason in candidate.comparison.reasons)
            blocked.append(_blocked(candidate, reasons))
            continue

        if candidate.confidence not in {"verified", "probable"}:
            blocked.append(_blocked(candidate, ("unverified",)))
            continue

        alternative_price = candidate.landed_unit_price
        if alternative_price is None:
            raise ValueError("comparable candidate must have landed_unit_price")
        if alternative_price < _ZERO or baseline.price < _ZERO or annual_volume < _ZERO:
            raise ValueError("prices and annual_volume must not be negative")

        # A zero-priced baseline cannot have a cheaper non-negative quote.  It
        # is invalid for a percentage calculation, but it is also not an
        # opportunity, so leave it out of both output collections.
        if baseline.price == _ZERO:
            continue

        delta_per_unit = baseline.price - alternative_price
        if delta_per_unit <= _ZERO:
            continue
        delta_pct = delta_per_unit / baseline.price * _HUNDRED
        if delta_pct < min_delta_pct:
            continue

        currency = baseline.currency
        savings = identified(
            baseline.price,
            alternative_price,
            annual_volume,
            currency,
        )
        assumptions = _union_assumptions(candidate, baseline)
        proposal_confidence: ProposalConfidence = (
            "verified" if candidate.confidence == "verified" and not assumptions else "probable"
        )
        proposals.append(
            OpportunityProposal(
                kind="cheaper_quote",
                supplier_id=candidate.supplier_id,
                alternative_type="quote_line",
                alternative_id=candidate.quote_line_id,
                baseline_observation_id=baseline.observation_id,
                baseline_price=baseline.price,
                alternative_price=alternative_price,
                delta_per_unit=delta_per_unit,
                delta_pct=delta_pct,
                annual_volume=annual_volume,
                identified_savings=savings,
                currency=currency,
                confidence=proposal_confidence,
                assumptions=assumptions,
                needs_review=proposal_confidence == "probable",
                calc_text=(
                    f"({price(baseline.price)} - {price(alternative_price)}) x "
                    f"{format_quantity(annual_volume)} = "
                    f"{format_money(savings, currency)} {currency}/yr"
                ),
            )
        )

    proposals.sort(key=lambda proposal: (-proposal.identified_savings, proposal.supplier_id))
    return DetectResult(proposals=tuple(proposals), blocked=tuple(blocked))


__all__ = [
    "BlockedCandidate",
    "DetectResult",
    "OpportunityProposal",
    "QuoteCandidate",
    "detect",
]
