"""Model pricing loaded from configuration, never from provider code."""

import json
import logging
import os
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

LOGGER = logging.getLogger(__name__)
_MILLION = Decimal(1_000_000)
_PAIR_LENGTH = 2

type PricingRate = tuple[Decimal, Decimal]


def _rate_pair(value: object) -> PricingRate | None:
    if isinstance(value, Mapping):
        input_value = value.get("input_usd_per_mtok", value.get("input"))
        output_value = value.get("output_usd_per_mtok", value.get("output"))
        if input_value is None or output_value is None:
            return None
    elif isinstance(value, (list, tuple)) and len(value) == _PAIR_LENGTH:
        input_value, output_value = value
    else:
        return None

    try:
        return Decimal(str(input_value)), Decimal(str(output_value))
    except (InvalidOperation, ValueError):
        return None


def load_pricing(raw: str | None = None) -> dict[str, PricingRate]:
    """Parse ``AI_PRICING_JSON`` into decimal per-million-token rates."""

    configured = raw if raw is not None else os.getenv("AI_PRICING_JSON")
    if not configured:
        return {}
    try:
        decoded = json.loads(configured)
    except json.JSONDecodeError:
        LOGGER.warning("invalid AI_PRICING_JSON; pricing disabled")
        return {}
    if not isinstance(decoded, dict):
        LOGGER.warning("AI_PRICING_JSON must be an object; pricing disabled")
        return {}

    table: dict[str, PricingRate] = {}
    for model_id, value in decoded.items():
        if not isinstance(model_id, str):
            continue
        pair = _rate_pair(value)
        if pair is not None:
            table[model_id] = pair
    return table


def model_cost(
    model_id: str,
    input_tokens: int,
    output_tokens: int,
    *,
    raw: str | None = None,
) -> Decimal | None:
    """Calculate a model call's USD cost, or ``None`` for unknown pricing."""

    rates = load_pricing(raw)
    pair = rates.get(model_id)
    if pair is None:
        LOGGER.warning("unknown model pricing", extra={"model": model_id})
        return None
    input_rate, output_rate = pair
    return (Decimal(input_tokens) * input_rate + Decimal(output_tokens) * output_rate) / _MILLION


__all__ = ["PricingRate", "load_pricing", "model_cost"]
