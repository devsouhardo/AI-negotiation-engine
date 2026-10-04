"""Pure, deterministic supplier recommendation for one canonical item.

The service layer gathers the candidates (already-normalized landed prices,
comparison confidence, stored supplier score, contract constraints); this
module only ranks and explains them. No model is involved and every number
it emits is a ``Decimal`` it was given.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID

_UNVERIFIED = "unverified"
_MIN_COMPARABLE = 2
_DEFAULT_TIE_PCT = Decimal("0.01")

RecommendationStatus = Literal["recommended", "insufficient_data", "blocked"]


class ReasonCode(StrEnum):
    """Stable reason codes; the UI keys off these, never off the text."""

    LOWEST_LANDED = "lowest_landed"
    SCORE_TIEBREAK = "score_tiebreak"
    EXCLUDED_UNVERIFIED = "excluded_unverified"
    EXCLUDED_SCORE = "excluded_score"
    BLOCKED_EXCLUSIVITY = "blocked_exclusivity"
    WARNING_MIN_VOLUME = "warning_min_volume"


@dataclass(frozen=True, slots=True)
class Clause:
    """The contract clause a constraint reason cites, as evidence."""

    constraint_id: UUID
    clause_text: str
    clause_ref: str | None = None

    def cite(self) -> str:
        """Quote the clause, with its reference when one was extracted."""

        ref = f" (clause {self.clause_ref})" if self.clause_ref else ""
        return f'"{self.clause_text}"{ref}'


@dataclass(frozen=True, slots=True)
class Constraints:
    """Contract constraints held by one candidate supplier.

    ``exclusivity`` is an active exclusivity clause the buyer holds with this
    supplier. ``min_volume_unmet`` is an active minimum-volume commitment
    with this supplier that period-to-date spend has not yet met.
    """

    exclusivity: Clause | None = None
    min_volume_unmet: Clause | None = None


@dataclass(frozen=True, slots=True)
class Candidate:
    """One supplier's landed price for the item and the facts to judge it.

    ``landed`` is ``None`` when no normalized price exists (pending or
    unresolved); such a candidate is treated exactly like an unverified one.
    """

    supplier_id: UUID
    supplier_name: str
    landed: Decimal | None
    confidence: str
    score: Decimal | None
    constraints: Constraints = field(default_factory=Constraints)


@dataclass(frozen=True, slots=True)
class RecommendPolicy:
    """Buyer policy inputs: the score floor and the price tie band."""

    min_supplier_score: Decimal
    tie_pct: Decimal = _DEFAULT_TIE_PCT


@dataclass(frozen=True, slots=True)
class Reason:
    """One stable reason code, the supplier it is about, and human text."""

    code: ReasonCode
    supplier_id: UUID
    text: str
    clause: Clause | None = None


@dataclass(frozen=True, slots=True)
class Recommendation:
    """The recommended supplier (if any), why, and the ranked alternatives."""

    canonical_item_id: UUID
    status: RecommendationStatus
    supplier_id: UUID | None
    reasons: tuple[Reason, ...]
    alternatives: tuple[Candidate, ...]
    blocked_by_constraints: tuple[Reason, ...]
    chosen: Candidate | None = None


def _landed(candidate: Candidate) -> Decimal:
    if candidate.landed is None:
        raise ValueError("only candidates with a landed price are ranked")
    return candidate.landed


def _rank_key(candidate: Candidate) -> tuple[Decimal, str, str]:
    return (_landed(candidate), candidate.supplier_name, str(candidate.supplier_id))


def _score_key(candidate: Candidate) -> tuple[Decimal, Decimal, str, str]:
    # Highest score first; an unknown score never wins a tie over a known one.
    score = candidate.score if candidate.score is not None else Decimal("-1")
    return (-score, _landed(candidate), candidate.supplier_name, str(candidate.supplier_id))


def commitment_period_start(effective_at: date, period: str, today: date) -> date:
    """First day of the minimum-volume period that contains ``today``.

    A yearly commitment runs from the contract's effective-date anniversary;
    a monthly one from the first of the calendar month.
    """

    if period == "month":
        return today.replace(day=1)
    if period != "year":
        raise ValueError(f"unknown commitment period {period!r}")
    day = min(effective_at.day, 28) if effective_at.month == 2 else effective_at.day  # noqa: PLR2004
    anniversary = date(today.year, effective_at.month, day)
    if anniversary > today:
        anniversary = date(today.year - 1, effective_at.month, day)
    return max(anniversary, effective_at)


def _excluded_unverified(candidate: Candidate) -> Reason:
    return Reason(
        code=ReasonCode.EXCLUDED_UNVERIFIED,
        supplier_id=candidate.supplier_id,
        text=(
            f"{candidate.supplier_name} excluded: its price is unverified and cannot be "
            "compared until the open unit, pack, tax, currency or tier question is resolved."
        ),
    )


def _excluded_score(candidate: Candidate, policy: RecommendPolicy) -> Reason:
    return Reason(
        code=ReasonCode.EXCLUDED_SCORE,
        supplier_id=candidate.supplier_id,
        text=(
            f"{candidate.supplier_name} excluded: supplier score {candidate.score} is below "
            f"the policy minimum of {policy.min_supplier_score}."
        ),
    )


def _blocked_exclusivity(candidate: Candidate, holder: Candidate, clause: Clause) -> Reason:
    return Reason(
        code=ReasonCode.BLOCKED_EXCLUSIVITY,
        supplier_id=candidate.supplier_id,
        text=(
            f"{candidate.supplier_name} blocked: the contract with {holder.supplier_name} "
            f"is exclusive, {clause.cite()}."
        ),
        clause=clause,
    )


def _warning_min_volume(candidate: Candidate, clause: Clause) -> Reason:
    return Reason(
        code=ReasonCode.WARNING_MIN_VOLUME,
        supplier_id=candidate.supplier_id,
        text=(
            f"Warning: the minimum volume commitment with {candidate.supplier_name} is not "
            f"yet met this period, {clause.cite()}."
        ),
        clause=clause,
    )


def _choose(
    eligible: list[Candidate], policy: RecommendPolicy
) -> tuple[Candidate, Reason, list[Candidate]]:
    ranked = sorted(eligible, key=_rank_key)
    lowest = ranked[0]
    ceiling = _landed(lowest) * (Decimal("1") + policy.tie_pct)
    tied = [candidate for candidate in ranked if _landed(candidate) <= ceiling]
    chosen = min(tied, key=_score_key)
    if chosen is lowest:
        reason = Reason(
            code=ReasonCode.LOWEST_LANDED,
            supplier_id=chosen.supplier_id,
            text=(
                f"{chosen.supplier_name} has the lowest landed price, {chosen.landed} per unit, "
                "among comparable, verified-or-probable quotes."
            ),
        )
    else:
        reason = Reason(
            code=ReasonCode.SCORE_TIEBREAK,
            supplier_id=chosen.supplier_id,
            text=(
                f"{chosen.supplier_name} at {chosen.landed} per unit is within "
                f"{policy.tie_pct * 100}% of the lowest landed price ({lowest.supplier_name}, "
                f"{lowest.landed}); the tie goes to the higher supplier score "
                f"({chosen.score} vs {lowest.score})."
            ),
        )
    alternatives = [candidate for candidate in ranked if candidate is not chosen]
    return chosen, reason, alternatives


def recommend(
    canonical_item_id: UUID,
    candidates: Sequence[Candidate],
    policy: RecommendPolicy,
) -> Recommendation:
    """Recommend one supplier for ``canonical_item_id`` from its candidates.

    Unverified prices are excluded first. Fewer than two comparable prices
    left means ``insufficient_data``: one price is not a comparison. Then a
    known score below the policy floor excludes, and an exclusivity clause
    held with one supplier blocks switching to any other. The lowest landed
    price wins, except that a price within ``tie_pct`` of it with a higher
    score takes the tie. Do-not-cite is deliberately not an input: this is a
    buyer-facing recommendation, not a supplier-facing claim.
    """

    excluded: list[Reason] = []
    comparable: list[Candidate] = []
    for candidate in candidates:
        if candidate.confidence == _UNVERIFIED or candidate.landed is None:
            excluded.append(_excluded_unverified(candidate))
        else:
            comparable.append(candidate)

    if len(comparable) < _MIN_COMPARABLE:
        return Recommendation(
            canonical_item_id=canonical_item_id,
            status="insufficient_data",
            supplier_id=None,
            reasons=tuple(excluded),
            alternatives=(),
            blocked_by_constraints=(),
        )

    holders = [
        (candidate, clause)
        for candidate in candidates
        if (clause := candidate.constraints.exclusivity) is not None
    ]
    blocked: list[Reason] = []
    eligible: list[Candidate] = []
    for candidate in comparable:
        if candidate.score is not None and candidate.score < policy.min_supplier_score:
            excluded.append(_excluded_score(candidate, policy))
            continue
        other_holder = next(
            (
                (holder, clause)
                for holder, clause in holders
                if holder.supplier_id != candidate.supplier_id
            ),
            None,
        )
        if other_holder is not None:
            holder, clause = other_holder
            blocked.append(_blocked_exclusivity(candidate, holder, clause))
            continue
        eligible.append(candidate)

    if not eligible:
        return Recommendation(
            canonical_item_id=canonical_item_id,
            status="blocked",
            supplier_id=None,
            reasons=(*excluded, *blocked),
            alternatives=(),
            blocked_by_constraints=tuple(blocked),
        )

    chosen, why, alternatives = _choose(eligible, policy)
    warnings = [
        _warning_min_volume(candidate, candidate.constraints.min_volume_unmet)
        for candidate in candidates
        if candidate.constraints.min_volume_unmet is not None
        and candidate.supplier_id != chosen.supplier_id
    ]
    return Recommendation(
        canonical_item_id=canonical_item_id,
        status="recommended",
        supplier_id=chosen.supplier_id,
        reasons=(why, *excluded, *blocked, *warnings),
        alternatives=tuple(alternatives),
        blocked_by_constraints=tuple(blocked),
        chosen=chosen,
    )


__all__ = [
    "Candidate",
    "Clause",
    "Constraints",
    "Reason",
    "ReasonCode",
    "RecommendPolicy",
    "Recommendation",
    "RecommendationStatus",
    "commitment_period_start",
    "recommend",
]
