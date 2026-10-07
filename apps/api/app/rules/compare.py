"""Pure rules for deciding whether two normalized prices are comparable."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from app.rules.normalize import DELIVERED_INCOTERMS
from app.rules.types import Assumption, NormalizedPrice, Unresolved


class BlockReason(StrEnum):
    """The deterministic reasons a comparison must not be created."""

    PACK_UNRESOLVED = "pack_unresolved"
    TAX_UNRESOLVED = "tax_unresolved"
    FX_UNAVAILABLE = "fx_unavailable"
    TIER_INCOMPATIBLE = "tier_incompatible"
    INCOTERM_MATERIAL_DIFFERENCE = "incoterm_material_difference"
    SITE_MISMATCH = "site_mismatch"
    RATIO_UNEXPLAINED = "ratio_unexplained"
    NON_POSITIVE_PRICE = "non_positive_price"


NormalizedResult = NormalizedPrice | Unresolved
QuantityTier = tuple[Decimal, Decimal | None]


@dataclass(frozen=True, slots=True)
class Candidate:
    """A normalized quote candidate and the facts needed to compare it."""

    normalized: NormalizedResult
    quantity_tier: QuantityTier
    incoterm: str | None
    site_id: str | None
    pack_confirmed: bool = True


@dataclass(frozen=True, slots=True)
class ComparePolicy:
    """Buyer policy inputs used by the comparison rules."""

    typical_order_quantity: Decimal
    compare_across_sites: bool = False
    ratio_threshold: Decimal = Decimal("10")


@dataclass(frozen=True, slots=True)
class Comparable:
    """A comparison that passed every blocking rule."""

    assumptions: tuple[Assumption, ...]


@dataclass(frozen=True, slots=True)
class Blocked:
    """A comparison that must not be used to create an opportunity."""

    reasons: tuple[BlockReason | str, ...]


_COLLECTED_INCOTERMS = frozenset({"EXW", "FCA", "FAS", "FOB"})
_UNRESOLVED_REASON_MAP: dict[str, BlockReason] = {
    "pack_unconfirmed": BlockReason.PACK_UNRESOLVED,
    "pack_unresolved": BlockReason.PACK_UNRESOLVED,
    "tax_unknown": BlockReason.TAX_UNRESOLVED,
    "tax_unresolved": BlockReason.TAX_UNRESOLVED,
    "fx_unavailable": BlockReason.FX_UNAVAILABLE,
}


def _add_reason(reasons: list[BlockReason | str], reason: BlockReason | str) -> None:
    if reason not in reasons:
        reasons.append(reason)


def _candidate_reasons(candidate: Candidate, reasons: list[BlockReason | str]) -> None:
    if not candidate.pack_confirmed:
        _add_reason(reasons, BlockReason.PACK_UNRESOLVED)
    if isinstance(candidate.normalized, Unresolved):
        for unresolved_reason in candidate.normalized.reasons:
            _add_reason(
                reasons,
                _UNRESOLVED_REASON_MAP.get(unresolved_reason, unresolved_reason),
            )


def _in_tier(quantity: Decimal, tier: QuantityTier) -> bool:
    minimum, maximum = tier
    return quantity >= minimum and (maximum is None or quantity <= maximum)


def _has_unknown_exw_freight(candidate: Candidate) -> bool:
    if candidate.incoterm is None or candidate.incoterm.upper() not in {"EXW", "FCA"}:
        return False
    if isinstance(candidate.normalized, Unresolved):
        return True
    return any(
        assumption.code == "freight_unknown_exw" for assumption in candidate.normalized.assumptions
    )


def _incoterm_groups_differ(first: str | None, second: str | None) -> bool:
    first_group = (
        "delivered"
        if first is not None and first.upper() in DELIVERED_INCOTERMS
        else "collected"
        if first is not None and first.upper() in _COLLECTED_INCOTERMS
        else None
    )
    second_group = (
        "delivered"
        if second is not None and second.upper() in DELIVERED_INCOTERMS
        else "collected"
        if second is not None and second.upper() in _COLLECTED_INCOTERMS
        else None
    )
    return first_group is not None and second_group is not None and first_group != second_group


def _assumption_union(first: Candidate, second: Candidate) -> tuple[Assumption, ...]:
    assumptions: list[Assumption] = []
    for candidate in (first, second):
        if not isinstance(candidate.normalized, NormalizedPrice):
            continue
        for assumption in candidate.normalized.assumptions:
            if assumption not in assumptions:
                assumptions.append(assumption)
    return tuple(assumptions)


def can_compare(
    a: Candidate,
    b: Candidate,
    policy: ComparePolicy,
) -> Comparable | Blocked:
    """Return whether two candidates may be used in the same comparison."""

    reasons: list[BlockReason | str] = []
    _candidate_reasons(a, reasons)
    _candidate_reasons(b, reasons)

    typical_quantity = policy.typical_order_quantity
    if not _in_tier(typical_quantity, a.quantity_tier) or not _in_tier(
        typical_quantity, b.quantity_tier
    ):
        _add_reason(reasons, BlockReason.TIER_INCOMPATIBLE)

    if _incoterm_groups_differ(a.incoterm, b.incoterm) and (
        _has_unknown_exw_freight(a) or _has_unknown_exw_freight(b)
    ):
        _add_reason(reasons, BlockReason.INCOTERM_MATERIAL_DIFFERENCE)

    if not policy.compare_across_sites and a.site_id != b.site_id:
        _add_reason(reasons, BlockReason.SITE_MISMATCH)

    if isinstance(a.normalized, NormalizedPrice) and isinstance(b.normalized, NormalizedPrice):
        first_price = a.normalized.landed_unit_price
        second_price = b.normalized.landed_unit_price
        larger = max(first_price, second_price)
        smaller = min(first_price, second_price)
        # normalize() already refuses these; a landed price at or below zero is never
        # comparable however it was built (#622).
        if smaller <= 0:
            _add_reason(reasons, BlockReason.NON_POSITIVE_PRICE)
        elif larger / smaller >= policy.ratio_threshold:
            _add_reason(reasons, BlockReason.RATIO_UNEXPLAINED)

    if reasons:
        return Blocked(reasons=tuple(reasons))
    return Comparable(assumptions=_assumption_union(a, b))


def naive_ratio(
    baseline_quoted: Decimal | None,
    baseline_currency: str,
    quoted: Decimal | None,
    quoted_currency: str,
) -> Decimal | None:
    """How many times cheaper a quote looks on the numbers as written (#640).

    The baseline's quoted price over the supplier's quoted number, both before
    normalization, rounded half-up to a whole number: 48.00 / 0.55 is 87. None
    when either number is missing or zero or the currencies differ: no ratio
    is better than a wrong one.
    """

    if not baseline_quoted or not quoted or baseline_currency != quoted_currency:
        return None
    return (baseline_quoted / quoted).quantize(Decimal(1), rounding=ROUND_HALF_UP)


__all__ = [
    "BlockReason",
    "Blocked",
    "Candidate",
    "Comparable",
    "ComparePolicy",
    "NormalizedResult",
    "QuantityTier",
    "can_compare",
    "naive_ratio",
]
