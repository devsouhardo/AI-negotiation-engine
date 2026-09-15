"""Validation and response-shaping tests for negotiation policy schemas."""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest
from app.schemas.policy import NegotiationPolicyRead, NegotiationPolicyUpdate
from pydantic import ValidationError


def _row() -> SimpleNamespace:
    return SimpleNamespace(
        id=UUID("11111111-1111-1111-1111-111111111111"),
        tenant_id=UUID("22222222-2222-2222-2222-222222222222"),
        max_concession_pct=Decimal("12.00"),
        min_supplier_score=60,
        spend_high_threshold=Decimal("25000.000000"),
        payment_terms_max_days=60,
        allow_volume_commitments=False,
        allow_contract_changes=False,
        auto_send_low_risk=True,
        medium_requires_approval=True,
        created_at=datetime(2026, 9, 15, tzinfo=UTC),
        updated_at=datetime(2026, 9, 15, tzinfo=UTC),
    )


def test_update_rejects_concession_above_30() -> None:
    with pytest.raises(ValidationError):
        NegotiationPolicyUpdate(max_concession_pct=Decimal("31"))


def test_update_rejects_contract_changes_true() -> None:
    with pytest.raises(ValidationError, match="contract changes are not available in MVP"):
        NegotiationPolicyUpdate(allow_contract_changes=True)


def test_update_rejects_score_out_of_range() -> None:
    with pytest.raises(ValidationError):
        NegotiationPolicyUpdate(min_supplier_score=101)

    with pytest.raises(ValidationError):
        NegotiationPolicyUpdate(min_supplier_score=-1)


def test_update_rejects_spend_threshold_not_positive() -> None:
    with pytest.raises(ValidationError):
        NegotiationPolicyUpdate(spend_high_threshold=Decimal("0"))


def test_update_rejects_payment_terms_out_of_range() -> None:
    with pytest.raises(ValidationError):
        NegotiationPolicyUpdate(payment_terms_max_days=181)


def test_update_allows_partial_patch() -> None:
    patch = NegotiationPolicyUpdate(max_concession_pct=Decimal("15"))

    assert patch.max_concession_pct == Decimal("15")
    assert patch.min_supplier_score is None
    assert patch.allow_contract_changes is None


def test_read_round_trips_row() -> None:
    result = NegotiationPolicyRead.model_validate(_row())

    assert result.max_concession_pct == Decimal("12.00")
    assert result.allow_contract_changes is False
    assert result.auto_send_low_risk is True
