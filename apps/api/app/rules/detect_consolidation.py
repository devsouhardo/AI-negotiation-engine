"""Pure detection of consolidation opportunities across purchase-history suppliers.

Consolidation requires at least two suppliers with actual purchase history
(invoice or PO); a quote alone is never enough to prove a supplier could
absorb the volume, so it is never a consolidation candidate.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from uuid import UUID

from app.rules.baseline import Baseline
from app.rules.compare import Blocked, Comparable
from app.rules.display import price
from app.rules.savings import format_money, format_quantity, identified

_PURCHASE_SOURCE_TYPES = frozenset({"invoice", "po"})
_ELIGIBLE_CONFIDENCE = frozenset({"verified", "probable"})
_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
_MIN_PURCHASE_SUPPLIERS = 2


@dataclass(frozen=True, slots=True)
class SupplierPrice:
    """One supplier's normalized price observation, with its comparison result."""

    supplier_id: UUID
    observation_id: UUID
    price: Decimal
    source_type: str
    confidence: str
    comparison: Comparable | Blocked
    assumptions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ConsolidationProposal:
    """A deterministic proposal to consolidate purchases onto one supplier."""

    kind: Literal["consolidation"]
    supplier_id: UUID
    baseline_observation_id: UUID
    alternative_type: Literal["price_observation"]
    alternative_id: UUID
    baseline_price: Decimal
    alternative_price: Decimal
    delta_per_unit: Decimal
    annual_volume: Decimal
    identified_savings: Decimal
    currency: str
    confidence: Literal["verified", "probable"]
    supplier_count: int
    assumptions: tuple[str, ...]
    calc_text: str


def detect(
    baseline: Baseline,
    prices: Sequence[SupplierPrice],
    *,
    annual_volume: Decimal,
    min_delta_pct: Decimal = Decimal("2"),
) -> ConsolidationProposal | None:
    """Find the cheapest comparable purchase-history supplier to consolidate onto."""

    purchase_prices = [price for price in prices if price.source_type in _PURCHASE_SOURCE_TYPES]
    purchase_suppliers = {price.supplier_id for price in purchase_prices}
    if len(purchase_suppliers) < _MIN_PURCHASE_SUPPLIERS:
        return None

    baseline_entry = next(
        (price for price in prices if price.observation_id == baseline.observation_id), None
    )
    if baseline_entry is None:
        raise ValueError("baseline observation not found among prices")
    baseline_supplier_id = baseline_entry.supplier_id

    candidates = [
        price
        for price in purchase_prices
        if isinstance(price.comparison, Comparable)
        and price.confidence in _ELIGIBLE_CONFIDENCE
        and price.supplier_id != baseline_supplier_id
    ]
    if not candidates:
        return None

    best = min(candidates, key=lambda price: (price.price, price.supplier_id))

    delta_per_unit = baseline.price - best.price
    if delta_per_unit <= _ZERO:
        return None
    delta_pct = delta_per_unit / baseline.price * _HUNDRED
    if delta_pct < min_delta_pct:
        return None

    currency = baseline.currency
    savings = identified(baseline.price, best.price, annual_volume, currency)

    supplier_count = len({price.supplier_id for price in prices} | {baseline_supplier_id})

    history_verified = all(
        price.confidence == "verified" and not price.assumptions
        for price in purchase_prices
        if isinstance(price.comparison, Comparable)
    )
    baseline_verified = (
        not baseline.assumptions
        and baseline_entry.confidence == "verified"
        and not baseline_entry.assumptions
    )
    best_verified = best.confidence == "verified" and not best.assumptions
    confidence: Literal["verified", "probable"] = (
        "verified" if baseline_verified and best_verified and history_verified else "probable"
    )

    assumptions = tuple(sorted(set(baseline.assumptions) | set(best.assumptions)))

    return ConsolidationProposal(
        kind="consolidation",
        supplier_id=best.supplier_id,
        baseline_observation_id=baseline.observation_id,
        alternative_type="price_observation",
        alternative_id=best.observation_id,
        baseline_price=baseline.price,
        alternative_price=best.price,
        delta_per_unit=delta_per_unit,
        annual_volume=annual_volume,
        identified_savings=savings,
        currency=currency,
        confidence=confidence,
        supplier_count=supplier_count,
        assumptions=assumptions,
        calc_text=(
            f"({price(baseline.price)} - {price(best.price)}) x "
            f"{format_quantity(annual_volume)} = "
            f"{format_money(savings, currency)} {currency}/yr"
        ),
    )


__all__ = ["ConsolidationProposal", "SupplierPrice", "detect"]
