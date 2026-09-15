"""Deterministic confidence levels for normalized price comparisons."""

from enum import StrEnum

from app.rules.compare import Blocked, Comparable


class Confidence(StrEnum):
    """The only confidence levels a comparison can receive."""

    VERIFIED = "verified"
    PROBABLE = "probable"
    UNVERIFIED = "unverified"


# These assumptions preserve a usable comparison while still requiring human
# review.  The assumption objects on Comparable carry the UI-facing details.
SOFT_ASSUMPTIONS: frozenset[str] = frozenset(
    {
        "freight_unknown_exw",
        "incoterm_inferred_from_history",
        "payment_terms_assumed_default",
        "effective_date_assumed_quote_date",
    }
)

# Assumptions not in SOFT_ASSUMPTIONS are hard by default.  Keep this explicit
# table for callers and future known hard codes; unknown codes remain hard too.
HARD_ASSUMPTIONS: frozenset[str] = frozenset()


def assess(comparison: Comparable | Blocked, evidence_complete: bool) -> Confidence:
    """Assign a three-level confidence to a deterministic comparison result."""

    if isinstance(comparison, Blocked) or not evidence_complete:
        return Confidence.UNVERIFIED

    if not comparison.assumptions:
        return Confidence.VERIFIED

    if all(assumption.code in SOFT_ASSUMPTIONS for assumption in comparison.assumptions):
        return Confidence.PROBABLE
    return Confidence.UNVERIFIED


__all__ = [
    "HARD_ASSUMPTIONS",
    "SOFT_ASSUMPTIONS",
    "Confidence",
    "assess",
]
