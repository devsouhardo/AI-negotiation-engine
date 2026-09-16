"""Pure deterministic detectors for historical and contract price increases."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from app.rules.baseline import ObservationView
from app.rules.savings import format_money, identified

ProposalKind = Literal["price_anomaly", "contract_breach"]
ProposalConfidence = Literal["verified", "probable"]

_ZERO = Decimal("0")
_ONE = Decimal("1")
_HUNDRED = Decimal("100")
_PERCENT_PLACES = Decimal("0.1")
_MIN_HISTORY_OBSERVATIONS = 3
_MIN_CAP_OBSERVATIONS = 2


@dataclass(frozen=True, slots=True)
class PriceAdjustmentCap:
    """A validated annual price-adjustment constraint and its evidence."""

    constraint_id: UUID
    contract_id: UUID
    max_pct: Decimal
    basis: Literal["annual"]
    clause_text: str
    page: int | None
    effective_at: date
    expires_at: date | None


@dataclass(frozen=True, slots=True)
class AnomalyProposal:
    """A deterministic price-increase recommendation."""

    kind: ProposalKind
    supplier_id: UUID
    baseline_observation_id: UUID
    alternative_type: Literal["price_observation"]
    alternative_id: UUID
    prior_price: Decimal
    latest_price: Decimal
    reference_price: Decimal
    increase_pct: Decimal
    target_price: Decimal
    delta_per_unit: Decimal
    annual_volume: Decimal
    identified_savings: Decimal
    currency: str
    confidence: ProposalConfidence
    constraint_id: UUID | None
    calc_text: str


def median(values: Sequence[Decimal]) -> Decimal:
    """Return the exact Decimal median without converting values to floats."""

    if not values:
        raise ValueError("median requires at least one value")

    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / Decimal("2")


def _supplier_matches(observation: ObservationView, supplier_id: UUID) -> bool:
    """Use an optional supplier field when a view carries one.

    The baseline view is already scoped by its service caller and predates the
    supplier field needed by this detector.  Newer callers may supply it;
    views without it are treated as already scoped to ``supplier_id``.
    """

    observed_supplier = getattr(observation, "supplier_id", None)
    return observed_supplier is None or observed_supplier == supplier_id


def _is_eligible_invoice(
    observation: ObservationView,
    *,
    supplier_id: UUID,
    as_of: date,
    window_start: date | None = None,
) -> bool:
    price = observation.normalized_unit_price
    return (
        _supplier_matches(observation, supplier_id)
        and observation.source_type == "invoice"
        and observation.paid
        and observation.normalization_status == "normalized"
        and price is not None
        and observation.observed_at <= as_of
        and (window_start is None or observation.observed_at >= window_start)
    )


def _confidence(observations: Sequence[ObservationView]) -> ProposalConfidence:
    """Downgrade when an input view explicitly carries non-verified confidence."""

    all_verified = all(
        getattr(observation, "confidence", "verified") == "verified" for observation in observations
    )
    if all_verified:
        return "verified"
    return "probable"


def _increase_pct(latest: Decimal, reference: Decimal) -> Decimal | None:
    if reference <= _ZERO:
        return None
    return ((latest - reference) / reference * _HUNDRED).quantize(_PERCENT_PLACES)


def _number(value: Decimal) -> str:
    """Render a Decimal without scientific notation or insignificant zeroes."""

    rendered = format(value, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered


def _volume_text(value: Decimal) -> str:
    rendered = format(value, ",f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered


def _eligible_history(
    observations: Sequence[ObservationView],
    *,
    supplier_id: UUID,
    as_of: date,
    window_days: int,
) -> list[ObservationView]:
    window_start = as_of - timedelta(days=window_days)
    return sorted(
        (
            observation
            for observation in observations
            if _is_eligible_invoice(
                observation,
                supplier_id=supplier_id,
                as_of=as_of,
                window_start=window_start,
            )
        ),
        key=lambda observation: (observation.observed_at, observation.id),
    )


def vs_history(  # noqa: PLR0913 -- public rule signature from issue #238
    observations: Sequence[ObservationView],
    *,
    supplier_id: UUID,
    as_of: date,
    annual_volume: Decimal,
    threshold_pct: Decimal = Decimal("5"),
    window_days: int = 365,
) -> AnomalyProposal | None:
    """Detect a price increase over the median of at least two prior invoices."""

    eligible = _eligible_history(
        observations,
        supplier_id=supplier_id,
        as_of=as_of,
        window_days=window_days,
    )
    if len(eligible) < _MIN_HISTORY_OBSERVATIONS:
        return None

    latest = eligible[-1]
    priors = eligible[:-1]
    prior_prices = [observation.normalized_unit_price for observation in priors]
    latest_price = latest.normalized_unit_price
    if latest_price is None or any(price is None for price in prior_prices):
        return None
    prices = [price for price in prior_prices if price is not None]
    reference_price = median(prices)
    increase_pct = _increase_pct(latest_price, reference_price)
    if increase_pct is None or increase_pct < threshold_pct:
        return None

    delta_per_unit = latest_price - reference_price
    savings = identified(latest_price, reference_price, annual_volume, latest.currency)
    return AnomalyProposal(
        kind="price_anomaly",
        supplier_id=supplier_id,
        baseline_observation_id=priors[-1].id,
        alternative_type="price_observation",
        alternative_id=latest.id,
        prior_price=priors[-1].normalized_unit_price or reference_price,
        latest_price=latest_price,
        reference_price=reference_price,
        increase_pct=increase_pct,
        target_price=reference_price,
        delta_per_unit=delta_per_unit,
        annual_volume=annual_volume,
        identified_savings=savings,
        currency=latest.currency,
        confidence=_confidence(eligible),
        constraint_id=None,
        calc_text=(
            f"({latest_price} - {reference_price}) x {_volume_text(annual_volume)} = "
            f"{format_money(savings, latest.currency)} {latest.currency}/yr"
        ),
    )


def _cap_active(cap: PriceAdjustmentCap, as_of: date) -> bool:
    return cap.effective_at <= as_of and (cap.expires_at is None or as_of <= cap.expires_at)


def vs_contract_cap(
    observations: Sequence[ObservationView],
    cap: PriceAdjustmentCap,
    *,
    supplier_id: UUID,
    as_of: date,
    annual_volume: Decimal,
) -> AnomalyProposal | None:
    """Detect a paid-invoice price above an active contract adjustment cap."""

    if not _cap_active(cap, as_of):
        return None

    observations_in_period = [
        observation
        for observation in observations
        if _is_eligible_invoice(observation, supplier_id=supplier_id, as_of=as_of)
        and observation.observed_at >= cap.effective_at
        and (cap.expires_at is None or observation.observed_at <= cap.expires_at)
    ]
    ordered = sorted(
        observations_in_period,
        key=lambda observation: (observation.observed_at, observation.id),
    )
    if len(ordered) < _MIN_CAP_OBSERVATIONS:
        return None

    latest = ordered[-1]
    prior_candidates = [
        observation for observation in ordered if observation.observed_at < latest.observed_at
    ]
    if not prior_candidates:
        return None
    prior = prior_candidates[-1]
    prior_price = prior.normalized_unit_price
    latest_price = latest.normalized_unit_price
    if prior_price is None or latest_price is None:
        return None

    factor = _ONE + cap.max_pct / _HUNDRED
    reference_price = prior_price * factor
    if latest_price <= reference_price:
        return None

    increase_pct = _increase_pct(latest_price, prior_price)
    if increase_pct is None:
        increase_pct = _ZERO
    delta_per_unit = latest_price - reference_price
    savings = identified(latest_price, reference_price, annual_volume, latest.currency)
    return AnomalyProposal(
        kind="contract_breach",
        supplier_id=supplier_id,
        baseline_observation_id=prior.id,
        alternative_type="price_observation",
        alternative_id=latest.id,
        prior_price=prior_price,
        latest_price=latest_price,
        reference_price=reference_price,
        increase_pct=increase_pct,
        target_price=reference_price,
        delta_per_unit=delta_per_unit,
        annual_volume=annual_volume,
        identified_savings=savings,
        currency=latest.currency,
        confidence="verified",
        constraint_id=cap.constraint_id,
        calc_text=(
            f"({latest_price} - {prior_price} x {_number(factor)}) x "
            f"{_volume_text(annual_volume)} = {format_money(savings, latest.currency)} "
            f"{latest.currency}/yr"
        ),
    )


__all__ = [
    "AnomalyProposal",
    "PriceAdjustmentCap",
    "median",
    "vs_contract_cap",
    "vs_history",
]
