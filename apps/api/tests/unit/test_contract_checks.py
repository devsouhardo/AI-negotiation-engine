"""Deterministic checks around model-proposed contract clause spans."""

from decimal import Decimal

import pytest
from app.ai.extract_contract import ContractExtraction
from app.rules.contract_checks import validate_extraction


def _extraction(kind: str, value: dict[str, object], text: str) -> ContractExtraction:
    return ContractExtraction.model_validate(
        {
            "constraints": [
                {
                    "kind": kind,
                    "value": value,
                    "clause_text": text,
                    "page": 1,
                    "char_start": 0,
                    "char_end": len(text),
                    "confidence": "0.95",
                }
            ]
        }
    )


def test_dates_order() -> None:
    text = "Effective 2026-10-01; expires 2025-09-30."
    extraction = _extraction(
        "dates",
        {"effective_at": "2026-10-01", "expires_at": "2025-09-30"},
        text,
    )
    with pytest.raises(ValueError, match="expires_at"):
        validate_extraction(extraction, {1: text})


def test_percent_bounds() -> None:
    text = "Price increases are capped at 101 percent annually."
    extraction = _extraction(
        "price_adjustment",
        {"cap_pct": Decimal("101"), "index": None, "frequency": "annual"},
        text,
    )
    with pytest.raises(ValueError, match="0 and 100"):
        validate_extraction(extraction, {1: text})


def test_span_match() -> None:
    text = "Payment is due Net 45."
    extraction = _extraction(
        "payment_terms",
        {"net_days": 45, "discount_pct": None, "discount_days": None},
        "Payment is due Net 30.",
    )
    with pytest.raises(ValueError, match="span"):
        validate_extraction(extraction, {1: text})


__all__: list[str] = []
