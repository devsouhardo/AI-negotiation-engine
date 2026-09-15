"""Pure baseline price selection: latest paid invoice, same site, same pack, window."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID


@dataclass(frozen=True, slots=True)
class ObservationView:
    """A price observation as seen by baseline selection."""

    id: UUID
    source_type: str
    observed_at: date
    paid: bool
    site_id: UUID | None
    item_pack_id: UUID | None
    normalized_unit_price: Decimal | None
    normalization_status: str
    currency: str


@dataclass(frozen=True, slots=True)
class Baseline:
    """The one observation chosen as the comparison baseline."""

    observation_id: UUID
    price: Decimal
    source: str
    observed_at: date
    currency: str
    assumptions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class NoBaseline:
    """No defensible baseline could be established."""

    reason: str


def _tier(observation: ObservationView) -> int | None:
    """Rank an observation's source for baseline eligibility, or None if it can never be one."""

    if observation.source_type == "invoice":
        return 1 if observation.paid else None
    if observation.source_type == "po":
        return 2
    if observation.source_type == "catalog":
        return 3
    return None


def _is_normalized(observation: ObservationView) -> bool:
    return (
        observation.normalization_status == "normalized"
        and observation.normalized_unit_price is not None
    )


def _site_matches(observation_site_id: UUID | None, site_id: UUID | None) -> bool:
    return site_id is None or observation_site_id == site_id


def select(
    observations: Sequence[ObservationView],
    *,
    site_id: UUID | None,
    as_of: date,
    item_pack_id: UUID | None = None,
    window_days: int = 180,
) -> Baseline | NoBaseline:
    """Pick the baseline observation, or refuse when none is defensible."""

    tier_eligible = [
        (observation, tier)
        for observation in observations
        if _is_normalized(observation)
        and observation.observed_at <= as_of
        and (tier := _tier(observation)) is not None
    ]
    if not tier_eligible:
        return NoBaseline("no_normalized_observation")

    within_window = [
        (observation, tier)
        for observation, tier in tier_eligible
        if (as_of - observation.observed_at).days <= window_days
    ]
    if not within_window:
        return NoBaseline("outside_window")

    site_matched = [
        (observation, tier)
        for observation, tier in within_window
        if _site_matches(observation.site_id, site_id)
    ]
    if not site_matched:
        return NoBaseline("site_mismatch")

    best_tier = min(tier for _, tier in site_matched)
    same_tier = [observation for observation, tier in site_matched if tier == best_tier]

    assumptions: tuple[str, ...] = ()
    candidates = same_tier
    if item_pack_id is not None:
        pack_matched = [
            observation for observation in same_tier if observation.item_pack_id == item_pack_id
        ]
        if pack_matched:
            candidates = pack_matched
        else:
            assumptions = ("baseline_pack_differs",)

    chosen = min(
        candidates,
        key=lambda observation: (-observation.observed_at.toordinal(), observation.id),
    )
    price = chosen.normalized_unit_price
    if price is None:
        return NoBaseline("no_normalized_observation")

    return Baseline(
        observation_id=chosen.id,
        price=price,
        source=chosen.source_type,
        observed_at=chosen.observed_at,
        currency=chosen.currency,
        assumptions=assumptions,
    )


__all__ = ["Baseline", "NoBaseline", "ObservationView", "select"]
