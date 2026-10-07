"""Unit tests for deterministic price anomaly and contract-cap detectors."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

import pytest
from app.rules.baseline import ObservationView
from app.rules.detect_anomaly import (
    PriceAdjustmentCap,
    median,
    vs_contract_cap,
    vs_history,
)
from app.schemas.contract_constraint import PriceAdjustmentValue
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

_AS_OF = date(2026, 9, 5)
_SUPPLIER_APEX = UUID(int=1)
_SUPPLIER_OTHER = UUID(int=2)
_CONTRACT = UUID(int=3)
_CONSTRAINT = UUID(int=4)
_CURRENCY = "USD"


@dataclass(frozen=True)
class _RichObservation:
    """ObservationView plus fields persisted on price_observation rows.

    ``ObservationView`` predates anomaly detection and does not expose the
    supplier or normalization confidence fields.  The detector accepts the
    view's structural shape and reads these optional fields when a caller's
    view includes them.
    """

    id: UUID
    supplier_id: UUID
    source_type: str
    observed_at: date
    paid: bool
    site_id: UUID | None
    item_pack_id: UUID | None
    normalized_unit_price: Decimal | None
    normalization_status: str
    currency: str
    confidence: str = "verified"


def _obs(  # noqa: PLR0913 -- one argument per persisted observation fact
    *,
    price: str,
    observed_at: date,
    id_: UUID | None = None,
    supplier_id: UUID = _SUPPLIER_APEX,
    source_type: str = "invoice",
    paid: bool = True,
    normalized: bool = True,
    confidence: str = "verified",
) -> _RichObservation:
    return _RichObservation(
        id=id_ or uuid4(),
        supplier_id=supplier_id,
        source_type=source_type,
        observed_at=observed_at,
        paid=paid,
        site_id=None,
        item_pack_id=None,
        normalized_unit_price=Decimal(price) if normalized else None,
        normalization_status="normalized" if normalized else "unresolved",
        currency=_CURRENCY,
        confidence=confidence,
    )


def _observations(rows: list[_RichObservation]) -> list[ObservationView]:
    return cast("list[ObservationView]", rows)


def _cap(*, max_pct: str = "3", expires_at: date | None = date(2026, 9, 30)) -> PriceAdjustmentCap:
    return PriceAdjustmentCap(
        constraint_id=_CONSTRAINT,
        contract_id=_CONTRACT,
        max_pct=Decimal(max_pct),
        basis="annual",
        clause_text="Annual adjustment capped at 3% CPI.",
        page=12,
        effective_at=date(2025, 10, 1),
        expires_at=expires_at,
    )


def test_median_odd_and_even_counts_decimal() -> None:
    assert median([Decimal("0.470"), Decimal("0.520"), Decimal("0.910")]) == Decimal("0.520")
    assert median([Decimal("0.470"), Decimal("0.520")]) == Decimal("0.495")


def test_corrugated_box_breach_cap_0_8652_identified_2150_40() -> None:
    rows = _observations(
        [
            _obs(price="0.84", observed_at=date(2026, 6, 5)),
            _obs(price="0.91", observed_at=date(2026, 8, 20)),
        ]
    )
    result = vs_contract_cap(
        rows,
        _cap(),
        supplier_id=_SUPPLIER_APEX,
        as_of=_AS_OF,
        annual_volume=Decimal("48000"),
    )
    assert result is not None
    assert result.target_price == Decimal("0.8652")
    assert result.delta_per_unit == Decimal("0.0448")
    assert result.identified_savings == Decimal("2150.40")
    assert result.kind == "contract_breach"
    assert result.constraint_id == _CONSTRAINT


def test_breach_calc_text_format() -> None:
    rows = _observations(
        [
            _obs(price="0.84", observed_at=date(2026, 6, 5)),
            _obs(price="0.91", observed_at=date(2026, 8, 20)),
        ]
    )
    result = vs_contract_cap(
        rows,
        _cap(),
        supplier_id=_SUPPLIER_APEX,
        as_of=_AS_OF,
        annual_volume=Decimal("48000"),
    )
    assert result is not None
    assert result.calc_text == "(0.910 - 0.840 x 1.03) x 48,000 = 2,150.40 USD/yr"


@pytest.mark.parametrize(
    ("annual_volume", "rendered_volume", "expected_savings"),
    [
        (Decimal("2000.000000"), "2,000", "89.60"),
        (Decimal("2000.500000"), "2,000.5", "89.62"),
    ],
)
def test_breach_calc_text_formats_annual_volume_without_storage_scale(
    annual_volume: Decimal,
    rendered_volume: str,
    expected_savings: str,
) -> None:
    rows = _observations(
        [
            _obs(price="0.84", observed_at=date(2026, 6, 5)),
            _obs(price="0.91", observed_at=date(2026, 8, 20)),
        ]
    )
    result = vs_contract_cap(
        rows,
        _cap(),
        supplier_id=_SUPPLIER_APEX,
        as_of=_AS_OF,
        annual_volume=annual_volume,
    )

    assert result is not None
    assert result.calc_text == (
        f"(0.910 - 0.840 x 1.03) x {rendered_volume} = {expected_savings} USD/yr"
    )


def test_increase_within_cap_no_breach() -> None:
    rows = _observations(
        [
            _obs(price="0.84", observed_at=date(2026, 6, 5)),
            _obs(price="0.86", observed_at=date(2026, 8, 20)),
        ]
    )
    assert (
        vs_contract_cap(
            rows,
            _cap(),
            supplier_id=_SUPPLIER_APEX,
            as_of=_AS_OF,
            annual_volume=Decimal("48000"),
        )
        is None
    )


def test_increase_exactly_at_cap_no_breach() -> None:
    rows = _observations(
        [
            _obs(price="0.84", observed_at=date(2026, 6, 5)),
            _obs(price="0.8652", observed_at=date(2026, 8, 20)),
        ]
    )
    assert (
        vs_contract_cap(
            rows,
            _cap(),
            supplier_id=_SUPPLIER_APEX,
            as_of=_AS_OF,
            annual_volume=Decimal("48000"),
        )
        is None
    )


def test_expired_contract_cap_ignored() -> None:
    rows = _observations(
        [
            _obs(price="0.84", observed_at=date(2026, 6, 5)),
            _obs(price="0.91", observed_at=date(2026, 8, 20)),
        ]
    )
    assert (
        vs_contract_cap(
            rows,
            _cap(expires_at=date(2026, 9, 4)),
            supplier_id=_SUPPLIER_APEX,
            as_of=_AS_OF,
            annual_volume=Decimal("48000"),
        )
        is None
    )


def test_cap_needs_a_prior_observation() -> None:
    rows = _observations([_obs(price="0.91", observed_at=date(2026, 8, 20))])
    assert (
        vs_contract_cap(
            rows,
            _cap(),
            supplier_id=_SUPPLIER_APEX,
            as_of=_AS_OF,
            annual_volume=Decimal("48000"),
        )
        is None
    )


def test_gloves_history_anomaly_10_6_pct_over_median_0_470() -> None:
    rows = _observations(
        [
            _obs(price="0.470", observed_at=date(2026, 2, 11)),
            _obs(price="0.470", observed_at=date(2026, 5, 2)),
            _obs(price="0.520", observed_at=date(2026, 7, 14)),
        ]
    )
    result = vs_history(
        rows,
        supplier_id=_SUPPLIER_APEX,
        as_of=_AS_OF,
        annual_volume=Decimal("48000"),
    )
    assert result is not None
    assert result.increase_pct == Decimal("10.6")
    assert result.reference_price == Decimal("0.470")
    assert result.kind == "price_anomaly"


def test_history_below_threshold_none() -> None:
    rows = _observations(
        [
            _obs(price="0.470", observed_at=date(2026, 2, 11)),
            _obs(price="0.470", observed_at=date(2026, 5, 2)),
            _obs(price="0.490", observed_at=date(2026, 7, 14)),
        ]
    )
    assert (
        vs_history(
            rows,
            supplier_id=_SUPPLIER_APEX,
            as_of=_AS_OF,
            annual_volume=Decimal("48000"),
        )
        is None
    )


def test_history_one_prior_returns_none() -> None:
    rows = _observations(
        [
            _obs(price="0.470", observed_at=date(2026, 5, 2)),
            _obs(price="0.520", observed_at=date(2026, 7, 14)),
        ]
    )
    assert (
        vs_history(
            rows,
            supplier_id=_SUPPLIER_APEX,
            as_of=_AS_OF,
            annual_volume=Decimal("48000"),
        )
        is None
    )


def test_history_ignores_other_supplier_rows() -> None:
    rows = _observations(
        [
            _obs(price="0.470", observed_at=date(2026, 2, 11), supplier_id=_SUPPLIER_OTHER),
            _obs(price="0.470", observed_at=date(2026, 5, 2)),
            _obs(price="0.520", observed_at=date(2026, 7, 14)),
        ]
    )
    assert (
        vs_history(
            rows,
            supplier_id=_SUPPLIER_APEX,
            as_of=_AS_OF,
            annual_volume=Decimal("48000"),
        )
        is None
    )


def test_history_ignores_unpaid_and_unnormalized() -> None:
    rows = _observations(
        [
            _obs(price="0.470", observed_at=date(2026, 2, 11), paid=False),
            _obs(price="0.470", observed_at=date(2026, 5, 2), normalized=False),
            _obs(price="0.470", observed_at=date(2026, 6, 1)),
            _obs(price="0.520", observed_at=date(2026, 7, 14)),
        ]
    )
    assert (
        vs_history(
            rows,
            supplier_id=_SUPPLIER_APEX,
            as_of=_AS_OF,
            annual_volume=Decimal("48000"),
        )
        is None
    )


def test_history_probable_when_any_input_probable() -> None:
    rows = _observations(
        [
            _obs(price="0.470", observed_at=date(2026, 2, 11), confidence="probable"),
            _obs(price="0.470", observed_at=date(2026, 5, 2)),
            _obs(price="0.520", observed_at=date(2026, 7, 14)),
        ]
    )
    result = vs_history(
        rows,
        supplier_id=_SUPPLIER_APEX,
        as_of=_AS_OF,
        annual_volume=Decimal("48000"),
    )
    assert result is not None
    assert result.confidence == "probable"


def test_price_adjustment_value_schema_rejects_pct_over_100_and_negative() -> None:
    with pytest.raises(ValidationError):
        PriceAdjustmentValue(max_pct=Decimal("100.01"), basis="annual")
    with pytest.raises(ValidationError):
        PriceAdjustmentValue(max_pct=Decimal("-0.01"), basis="annual")


@st.composite
def _breach_inputs(
    draw: st.DrawFn,
) -> tuple[Decimal, Decimal, Decimal]:
    prior = draw(st.decimals(min_value=Decimal("0.01"), max_value=Decimal("100"), places=2))
    latest = draw(st.decimals(min_value=Decimal("0"), max_value=Decimal("100"), places=2))
    max_pct = draw(st.decimals(min_value=Decimal("0"), max_value=Decimal("100"), places=2))
    return prior, latest, max_pct


@given(values=_breach_inputs())
def test_property_breach_savings_zero_or_positive_and_monotonic_in_latest(
    values: tuple[Decimal, Decimal, Decimal],
) -> None:
    prior, latest, max_pct = values
    cap = _cap(max_pct=str(max_pct))

    def savings(price: Decimal) -> Decimal:
        rows = _observations(
            [
                _obs(price=str(prior), observed_at=date(2026, 6, 5)),
                _obs(price=str(price), observed_at=date(2026, 8, 20)),
            ]
        )
        proposal = vs_contract_cap(
            rows,
            cap,
            supplier_id=_SUPPLIER_APEX,
            as_of=_AS_OF,
            annual_volume=Decimal("48000"),
        )
        return Decimal("0") if proposal is None else proposal.identified_savings

    lower = min(latest, latest + Decimal("1"))
    higher = max(latest, latest + Decimal("1"))
    lower_savings = savings(lower)
    higher_savings = savings(higher)
    assert lower_savings >= Decimal("0")
    assert higher_savings >= lower_savings
