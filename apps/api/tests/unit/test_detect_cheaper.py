"""Tests for the pure cheaper-quote opportunity detector."""

from datetime import date
from decimal import Decimal
from typing import Literal, cast
from uuid import UUID

import pytest
from app.rules.baseline import Baseline, NoBaseline
from app.rules.compare import Blocked, Comparable
from app.rules.detect_cheaper import (
    BlockedCandidate,
    CandidateConfidence,
    DetectResult,
    QuoteCandidate,
    detect,
)
from hypothesis import given
from hypothesis import strategies as st


def _baseline(price: str = "0.520", *, assumptions: tuple[str, ...] = ()) -> Baseline:
    return Baseline(
        observation_id=UUID(int=1),
        price=Decimal(price),
        source="invoice",
        observed_at=date(2026, 7, 14),
        currency="USD",
        assumptions=assumptions,
    )


def _candidate(  # noqa: PLR0913 -- one argument per quote candidate fact
    index: int = 1,
    price: str | None = "0.488",
    *,
    supplier_id: UUID | None = None,
    currency: str = "USD",
    confidence: Literal["verified", "probable", "unverified"] = "verified",
    comparison: Comparable | Blocked | None = None,
    assumptions: tuple[str, ...] = (),
) -> QuoteCandidate:
    return QuoteCandidate(
        quote_line_id=UUID(int=100 + index),
        supplier_id=supplier_id if supplier_id is not None else UUID(int=200 + index),
        supplier_quote_id=UUID(int=300 + index),
        landed_unit_price=None if price is None else Decimal(price),
        currency=currency,
        confidence=confidence,
        comparison=Comparable(assumptions=()) if comparison is None else comparison,
        assumptions=assumptions,
    )


def _blocked(result: DetectResult, index: int = 0) -> BlockedCandidate:
    return result.blocked[index]


def test_gloves_meridian_emits_verified_3840() -> None:
    result = detect(
        _baseline(),
        [
            _candidate(1, "0.488"),
            _candidate(2, "0.470", comparison=Blocked(("unresolved_pack",))),
            _candidate(3, "0.420", comparison=Blocked(("tier_incompatible",))),
        ],
        annual_volume=Decimal("120000"),
    )

    assert len(result.proposals) == 1
    proposal = result.proposals[0]
    assert proposal.identified_savings == Decimal("3840.00")
    assert proposal.delta_per_unit == Decimal("0.032")
    assert proposal.confidence == "verified"
    assert proposal.calc_text == "(0.520 - 0.488) x 120,000 = 3,840.00 USD/yr"
    assert len(result.blocked) == 2


@pytest.mark.parametrize(
    ("annual_volume", "rendered_volume", "expected_savings"),
    [
        (Decimal("2000.000000"), "2,000", "64.00"),
        (Decimal("2000.500000"), "2,000.5", "64.02"),
    ],
)
def test_calc_text_formats_annual_volume_without_storage_scale(
    annual_volume: Decimal,
    rendered_volume: str,
    expected_savings: str,
) -> None:
    result = detect(
        _baseline(),
        [_candidate(1, "0.488")],
        annual_volume=annual_volume,
    )

    assert result.proposals[0].calc_text == (
        f"(0.520 - 0.488) x {rendered_volume} = {expected_savings} USD/yr"
    )


def test_crestline_unresolved_pack_blocked_no_proposal() -> None:
    result = detect(
        _baseline(),
        [_candidate(comparison=Blocked(("unresolved_pack",)))],
        annual_volume=Decimal("120000"),
    )

    assert result.proposals == ()
    assert _blocked(result).review_kind == "pack_mismatch"


def test_delta_gloves_tier_incompatible_blocked() -> None:
    result = detect(
        _baseline(),
        [_candidate(price="0.400", comparison=Blocked(("tier_incompatible",)))],
        annual_volume=Decimal("120000"),
    )

    assert result.proposals == ()
    assert _blocked(result).reasons == ("tier_incompatible",)
    assert _blocked(result).review_kind == "comparison_blocked"


def test_pallet_ratio_10_9x_creates_no_opportunity() -> None:
    result = detect(
        _baseline("14.20"),
        [_candidate(price="1.30", comparison=Blocked(("unexplained_ratio",)))],
        annual_volume=Decimal("1000"),
    )

    assert result.proposals == ()
    assert _blocked(result).review_kind == "pack_mismatch"


def test_unverified_candidate_blocked_even_when_cheaper() -> None:
    result = detect(
        _baseline(),
        [_candidate(price="0.100", confidence="unverified")],
        annual_volume=Decimal("120000"),
    )

    assert result.proposals == ()
    assert _blocked(result).reasons == ("unverified",)


def test_stretch_film_incoterm_assumed_is_probable_needs_review() -> None:
    result = detect(
        _baseline("4.85"),
        [_candidate(price="4.63", assumptions=("incoterm_inferred",))],
        annual_volume=Decimal("9600"),
    )

    proposal = result.proposals[0]
    assert proposal.identified_savings == Decimal("2112.00")
    assert proposal.confidence == "probable"
    assert proposal.needs_review is True
    assert "incoterm_inferred" in proposal.assumptions


def test_baseline_assumption_downgrades_to_probable() -> None:
    result = detect(
        _baseline(assumptions=("baseline_pack_differs",)),
        [_candidate()],
        annual_volume=Decimal("120000"),
    )

    proposal = result.proposals[0]
    assert proposal.confidence == "probable"
    assert proposal.needs_review is True
    assert proposal.assumptions == ("baseline_pack_differs",)


def test_below_threshold_not_emitted() -> None:
    result = detect(
        _baseline(),
        [_candidate(price="0.51012")],
        annual_volume=Decimal("120000"),
    )

    assert result.proposals == ()
    assert result.blocked == ()


def test_threshold_boundary_exactly_2_pct_emitted() -> None:
    result = detect(
        _baseline(),
        [_candidate(price="0.5096")],
        annual_volume=Decimal("120000"),
    )

    assert len(result.proposals) == 1
    assert result.proposals[0].delta_pct == Decimal("2.00")


def test_quote_above_baseline_not_emitted_and_not_blocked() -> None:
    result = detect(
        _baseline(),
        [_candidate(price="0.530")],
        annual_volume=Decimal("120000"),
    )

    assert result.proposals == ()
    assert result.blocked == ()


def test_no_baseline_blocks_everything() -> None:
    result = detect(
        NoBaseline("no_normalized_observation"),
        [
            _candidate(1, "0.488"),
            _candidate(2, None, confidence="unverified"),
        ],
        annual_volume=Decimal("120000"),
    )

    assert result.proposals == ()
    assert result.blocked == (
        BlockedCandidate(
            quote_line_id=UUID(int=101),
            supplier_id=UUID(int=201),
            reasons=("no_baseline",),
            review_kind="no_baseline",
        ),
        BlockedCandidate(
            quote_line_id=UUID(int=102),
            supplier_id=UUID(int=202),
            reasons=("no_baseline",),
            review_kind="no_baseline",
        ),
    )


def test_currency_mismatch_raises() -> None:
    with pytest.raises(ValueError, match="currency"):
        detect(
            _baseline(),
            [_candidate(currency="EUR")],
            annual_volume=Decimal("120000"),
        )


def test_sorted_by_savings_desc() -> None:
    result = detect(
        _baseline("1.00"),
        [
            _candidate(1, "0.90"),
            _candidate(2, "0.80"),
            _candidate(3, "0.95"),
        ],
        annual_volume=Decimal("10000"),
    )

    assert [proposal.alternative_price for proposal in result.proposals] == [
        Decimal("0.80"),
        Decimal("0.90"),
        Decimal("0.95"),
    ]


@st.composite
def _candidate_facts(draw: st.DrawFn) -> tuple[str, CandidateConfidence, bool]:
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
        "CandidateConfidence",
        draw(st.sampled_from(["verified", "probable", "unverified"])),
    )
    blocked = draw(st.booleans())
    return str(price), confidence, blocked


@given(facts=st.lists(_candidate_facts(), max_size=8))
def test_property_never_emits_when_blocked_or_unverified(
    facts: list[tuple[str, CandidateConfidence, bool]],
) -> None:
    candidates: list[QuoteCandidate] = []
    for index, (price, confidence, blocked) in enumerate(facts, start=1):
        comparison: Comparable | Blocked = (
            Blocked(("unresolved_pack",)) if blocked else Comparable(assumptions=())
        )
        candidates.append(_candidate(index, price, confidence=confidence, comparison=comparison))

    result = detect(
        _baseline("100"),
        candidates,
        annual_volume=Decimal("1000"),
    )
    candidates_by_line = {candidate.quote_line_id: candidate for candidate in candidates}

    for proposal in result.proposals:
        candidate = candidates_by_line[proposal.alternative_id]
        assert isinstance(candidate.comparison, Comparable)
        assert candidate.confidence in {"verified", "probable"}
        assert candidate.landed_unit_price is not None
        assert proposal.delta_pct >= Decimal("2")


@given(
    baseline_price=st.decimals(
        min_value=Decimal("0.01"),
        max_value=Decimal("100"),
        places=3,
        allow_nan=False,
        allow_infinity=False,
    ),
    alternative_price=st.decimals(
        min_value=Decimal("0.01"),
        max_value=Decimal("100"),
        places=3,
        allow_nan=False,
        allow_infinity=False,
    ),
    volume=st.decimals(
        min_value=Decimal("0"),
        max_value=Decimal("100000"),
        places=3,
        allow_nan=False,
        allow_infinity=False,
    ),
)
def test_property_identified_savings_never_negative(
    baseline_price: Decimal,
    alternative_price: Decimal,
    volume: Decimal,
) -> None:
    result = detect(
        _baseline(str(baseline_price)),
        [_candidate(price=str(alternative_price))],
        annual_volume=volume,
        min_delta_pct=Decimal("0"),
    )

    for proposal in result.proposals:
        assert proposal.identified_savings >= Decimal("0")
