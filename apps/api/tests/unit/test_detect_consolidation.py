"""Tests for the pure consolidation opportunity detector."""

from datetime import date
from decimal import Decimal
from typing import Literal, cast
from uuid import UUID

from app.rules.baseline import Baseline
from app.rules.compare import Blocked, Comparable
from app.rules.detect_consolidation import SupplierPrice, detect
from hypothesis import given
from hypothesis import strategies as st

APEX = UUID(int=1)
CRESTLINE = UUID(int=2)
MERIDIAN = UUID(int=3)

type PriceConfidence = Literal["verified", "probable", "unverified"]


def _baseline(
    price: str = "0.520",
    *,
    observation_id: UUID,
    assumptions: tuple[str, ...] = (),
) -> Baseline:
    return Baseline(
        observation_id=observation_id,
        price=Decimal(price),
        source="invoice",
        observed_at=date(2026, 7, 14),
        currency="USD",
        assumptions=assumptions,
    )


def _price(  # noqa: PLR0913 -- one argument per supplier price fact
    index: int,
    supplier_id: UUID,
    price: str,
    *,
    source_type: str = "invoice",
    confidence: PriceConfidence = "verified",
    comparison: Comparable | Blocked | None = None,
    assumptions: tuple[str, ...] = (),
) -> SupplierPrice:
    return SupplierPrice(
        supplier_id=supplier_id,
        observation_id=UUID(int=200 + index),
        price=Decimal(price),
        source_type=source_type,
        confidence=confidence,
        comparison=Comparable(assumptions=()) if comparison is None else comparison,
        assumptions=assumptions,
    )


def test_gloves_after_pack_confirm_verified_6000() -> None:
    apex = _price(1, APEX, "0.520", source_type="invoice")
    baseline = _baseline("0.520", observation_id=apex.observation_id)
    crestline = _price(2, CRESTLINE, "0.470", source_type="po")
    meridian = _price(3, MERIDIAN, "0.488", source_type="quote")

    result = detect(
        baseline,
        [apex, crestline, meridian],
        annual_volume=Decimal("120000"),
    )

    assert result is not None
    assert result.identified_savings == Decimal("6000.00")
    assert result.supplier_count == 3
    assert result.confidence == "verified"
    assert result.supplier_id == CRESTLINE
    assert result.alternative_id == crestline.observation_id
    assert result.baseline_observation_id == apex.observation_id
    assert result.alternative_type == "price_observation"
    assert result.calc_text == "(0.520 - 0.470) x 120,000 = 6,000.00 USD/yr"


def test_gloves_before_pack_confirm_crestline_blocked_returns_none_when_only_quote_is_cheaper() -> (
    None
):
    apex = _price(1, APEX, "0.520", source_type="invoice")
    baseline = _baseline("0.520", observation_id=apex.observation_id)
    crestline = _price(
        2,
        CRESTLINE,
        "0.470",
        source_type="po",
        comparison=Blocked(("unresolved_pack",)),
    )
    meridian = _price(3, MERIDIAN, "0.488", source_type="quote")

    result = detect(
        baseline,
        [apex, crestline, meridian],
        annual_volume=Decimal("120000"),
    )

    assert result is None


def test_single_purchase_supplier_returns_none() -> None:
    apex = _price(1, APEX, "0.520", source_type="invoice")
    baseline = _baseline("0.520", observation_id=apex.observation_id)
    meridian = _price(2, MERIDIAN, "0.400", source_type="quote")

    result = detect(baseline, [apex, meridian], annual_volume=Decimal("120000"))

    assert result is None


def test_probable_when_any_history_price_probable() -> None:
    apex = _price(1, APEX, "0.520", source_type="invoice")
    baseline = _baseline("0.520", observation_id=apex.observation_id)
    crestline = _price(2, CRESTLINE, "0.470", source_type="po")
    meridian = _price(3, MERIDIAN, "0.500", source_type="invoice", confidence="probable")

    result = detect(baseline, [apex, crestline, meridian], annual_volume=Decimal("120000"))

    assert result is not None
    assert result.confidence == "probable"
    assert result.supplier_id == CRESTLINE


def test_best_excludes_baseline_supplier() -> None:
    apex = _price(1, APEX, "0.520", source_type="invoice")
    baseline = _baseline("0.520", observation_id=apex.observation_id)
    apex_po = _price(2, APEX, "0.100", source_type="po")
    crestline = _price(3, CRESTLINE, "0.470", source_type="po")

    result = detect(baseline, [apex, apex_po, crestline], annual_volume=Decimal("120000"))

    assert result is not None
    assert result.supplier_id == CRESTLINE
    assert result.alternative_price == Decimal("0.470")


def test_below_threshold_none() -> None:
    apex = _price(1, APEX, "0.520", source_type="invoice")
    baseline = _baseline("0.520", observation_id=apex.observation_id)
    crestline = _price(2, CRESTLINE, "0.512", source_type="po")

    result = detect(baseline, [apex, crestline], annual_volume=Decimal("120000"))

    assert result is None


def test_unverified_price_ignored() -> None:
    apex = _price(1, APEX, "0.520", source_type="invoice")
    baseline = _baseline("0.520", observation_id=apex.observation_id)
    crestline_cheap_unverified = _price(
        2, CRESTLINE, "0.100", source_type="po", confidence="unverified"
    )
    meridian_history = _price(3, MERIDIAN, "0.480", source_type="invoice")

    result = detect(
        baseline,
        [apex, crestline_cheap_unverified, meridian_history],
        annual_volume=Decimal("120000"),
    )

    assert result is not None
    assert result.supplier_id == MERIDIAN
    assert result.alternative_price == Decimal("0.480")


@st.composite
def _price_facts(draw: st.DrawFn) -> tuple[str, PriceConfidence, bool]:
    price = draw(
        st.decimals(
            min_value=Decimal("0.01"),
            max_value=Decimal("100"),
            places=3,
            allow_nan=False,
            allow_infinity=False,
        )
    )
    confidence = cast(
        "PriceConfidence",
        draw(st.sampled_from(["verified", "probable", "unverified"])),
    )
    blocked = draw(st.booleans())
    return str(price), confidence, blocked


@given(facts=st.lists(_price_facts(), min_size=1, max_size=6))
def test_property_best_is_minimum_comparable_and_savings_nonnegative(
    facts: list[tuple[str, PriceConfidence, bool]],
) -> None:
    apex = _price(1, APEX, "1.000", source_type="invoice")
    baseline = _baseline("1.000", observation_id=apex.observation_id)

    prices = [apex]
    for offset, (price, confidence, blocked) in enumerate(facts, start=2):
        supplier_id = UUID(int=1000 + offset)
        comparison: Comparable | Blocked = (
            Blocked(("unresolved_pack",)) if blocked else Comparable(assumptions=())
        )
        prices.append(
            _price(
                offset,
                supplier_id,
                price,
                source_type="po",
                confidence=confidence,
                comparison=comparison,
            )
        )

    result = detect(
        baseline,
        prices,
        annual_volume=Decimal("1000"),
        min_delta_pct=Decimal("0"),
    )

    if result is None:
        return

    assert result.identified_savings >= Decimal("0")
    eligible = [
        p
        for p in prices
        if p.source_type in {"invoice", "po"}
        and isinstance(p.comparison, Comparable)
        and p.confidence in {"verified", "probable"}
        and p.supplier_id != APEX
    ]
    assert eligible
    min_price = min(p.price for p in eligible)
    assert result.alternative_price == min_price
