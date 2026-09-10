"""Contract constraint value validation tests."""

from decimal import Decimal

import pytest
from app.schemas.contract import ConstraintValue
from pydantic import TypeAdapter, ValidationError

_constraint_adapter: TypeAdapter[ConstraintValue] = TypeAdapter(ConstraintValue)


def _payload(kind: str, value: dict[str, object]) -> dict[str, object]:
    return {
        "kind": kind,
        "value": value,
        "clause_text": f"The {kind} clause.",
    }


def test_each_kind_accepts_its_shape() -> None:
    payloads: dict[str, dict[str, object]] = {
        "pricing": {"basis": "fixed_list"},
        "min_volume": {"amount": Decimal("300000"), "currency": "USD", "period": "year"},
        "payment_terms": {
            "net_days": 45,
            "discount_pct": Decimal("0.02"),
            "discount_days": 10,
        },
        "renewal": {"auto": True, "term_months": 12, "notice_days": 60},
        "termination": {"notice_days": 90, "for_convenience": True},
        "exclusivity": {"exclusive": False},
        "price_adjustment": {"index": "CPI", "cap_pct": Decimal("0.03")},
        "confidentiality": {"pricing_confidential": True},
    }

    for kind, value in payloads.items():
        parsed = _constraint_adapter.validate_python(_payload(kind, value))
        assert parsed.kind.value == kind
        assert parsed.value.model_dump()


def test_wrong_shape_for_kind_rejected() -> None:
    with pytest.raises(ValidationError):
        _constraint_adapter.validate_python(
            _payload("pricing", {"auto": True, "term_months": 12, "notice_days": 60})
        )


def test_cap_pct_above_one_rejected() -> None:
    with pytest.raises(ValidationError):
        _constraint_adapter.validate_python(
            _payload("price_adjustment", {"index": "CPI", "cap_pct": Decimal("1.01")})
        )
