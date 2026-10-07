"""Tests for the pure comparison blocking rules."""

from datetime import date
from decimal import Decimal

import pytest
from app.rules.compare import (
    Blocked,
    Candidate,
    Comparable,
    ComparePolicy,
    can_compare,
    naive_ratio,
)
from app.rules.types import Assumption, NormalizedPrice, Unresolved
from hypothesis import given
from hypothesis import strategies as st


def _normalized(
    price: str = "1.000000",
    *,
    assumptions: tuple[Assumption, ...] = (),
) -> NormalizedPrice:
    amount = Decimal(price)
    return NormalizedPrice(
        unit_price_ex_tax=amount,
        freight_per_unit=Decimal("0"),
        discount_per_unit=Decimal("0"),
        landed_unit_price=amount,
        currency="USD",
        fx_rate=Decimal("1"),
        fx_rate_date=date(2026, 1, 1),
        fx_source="identity",
        assumptions=assumptions,
    )


def _candidate(  # noqa: PLR0913
    price: str = "1.000000",
    *,
    normalized: NormalizedPrice | Unresolved | None = None,
    tier: tuple[str, str | None] = ("0", None),
    incoterm: str = "DAP",
    site_id: str = "harbor",
    pack_confirmed: bool = True,
) -> Candidate:
    return Candidate(
        normalized=_normalized(price) if normalized is None else normalized,
        quantity_tier=(
            Decimal(tier[0]),
            None if tier[1] is None else Decimal(tier[1]),
        ),
        incoterm=incoterm,
        site_id=site_id,
        pack_confirmed=pack_confirmed,
    )


def _policy(
    typical_order_quantity: str = "1000",
    *,
    compare_across_sites: bool = False,
    ratio_threshold: str = "10",
) -> ComparePolicy:
    return ComparePolicy(
        typical_order_quantity=Decimal(typical_order_quantity),
        compare_across_sites=compare_across_sites,
        ratio_threshold=Decimal(ratio_threshold),
    )


@pytest.mark.gate
def test_unresolved_side_blocks_with_reasons() -> None:
    result = can_compare(
        _candidate(
            normalized=Unresolved(reasons=("pack_unconfirmed", "tax_unknown")),
            pack_confirmed=False,
        ),
        _candidate(),
        _policy(),
    )

    assert isinstance(result, Blocked)
    assert result.reasons == ("pack_unresolved", "tax_unresolved")


def test_tax_unresolved_blocks() -> None:
    result = can_compare(
        _candidate(normalized=Unresolved(reasons=("tax_unknown",))),
        _candidate(),
        _policy(),
    )

    assert isinstance(result, Blocked)
    assert result.reasons == ("tax_unresolved",)


def test_fx_unavailable_blocks() -> None:
    result = can_compare(
        _candidate(normalized=Unresolved(reasons=("fx_unavailable",))),
        _candidate(),
        _policy(),
    )

    assert isinstance(result, Blocked)
    assert result.reasons == ("fx_unavailable",)


def test_tier_incompatible_delta_50000_min_vs_1000_order() -> None:
    result = can_compare(
        _candidate(tier=("50000", None)),
        _candidate(tier=("1", "10000")),
        _policy("1000"),
    )

    assert isinstance(result, Blocked)
    assert result.reasons == ("tier_incompatible",)


def test_incoterm_groups_block_unless_freight_allocated() -> None:
    blocked = can_compare(
        _candidate(incoterm="DAP"),
        _candidate(
            incoterm="EXW",
            normalized=_normalized(
                assumptions=(
                    Assumption(
                        code="freight_unknown_exw",
                        detail="No freight amount was provided for an EXW/FCA quote.",
                    ),
                )
            ),
        ),
        _policy(),
    )
    allowed = can_compare(
        _candidate(incoterm="DAP"),
        _candidate(incoterm="EXW"),
        _policy(),
    )

    assert isinstance(blocked, Blocked)
    assert blocked.reasons == ("incoterm_material_difference",)
    assert isinstance(allowed, Comparable)


def test_site_mismatch_blocks_unless_policy_allows() -> None:
    blocked = can_compare(
        _candidate(site_id="north"),
        _candidate(site_id="south"),
        _policy(),
    )
    allowed = can_compare(
        _candidate(site_id="north"),
        _candidate(site_id="south"),
        _policy(compare_across_sites=True),
    )

    assert isinstance(blocked, Blocked)
    assert blocked.reasons == ("site_mismatch",)
    assert isinstance(allowed, Comparable)


@pytest.mark.gate
def test_ratio_10x_blocks_even_when_both_normalized() -> None:
    result = can_compare(_candidate("10"), _candidate("1"), _policy())

    assert isinstance(result, Blocked)
    assert result.reasons == ("ratio_unexplained",)


def test_ratio_9_9x_allowed() -> None:
    result = can_compare(_candidate("9.9"), _candidate("1"), _policy())

    assert isinstance(result, Comparable)


def test_apex_vs_meridian_comparable_with_no_assumptions() -> None:
    result = can_compare(
        _candidate("0.480000", incoterm="DAP"),
        _candidate("0.488333", incoterm="EXW"),
        _policy(),
    )

    assert isinstance(result, Comparable)
    assert result.assumptions == ()


def test_all_reasons_collected() -> None:
    result = can_compare(
        _candidate(
            normalized=Unresolved(reasons=("pack_unconfirmed", "tax_unknown")),
            tier=("50000", None),
            incoterm="DAP",
            site_id="north",
            pack_confirmed=False,
        ),
        _candidate(
            normalized=Unresolved(reasons=("fx_unavailable",)),
            tier=("1", "10000"),
            incoterm="EXW",
            site_id="south",
        ),
        _policy(),
    )

    assert isinstance(result, Blocked)
    assert result.reasons == (
        "pack_unresolved",
        "tax_unresolved",
        "fx_unavailable",
        "tier_incompatible",
        "incoterm_material_difference",
        "site_mismatch",
    )


@given(
    landed=st.decimals(max_value=0, places=6, allow_nan=False, allow_infinity=False),
    other=st.decimals(min_value=-10, max_value=10, places=6, allow_nan=False, allow_infinity=False),
    first=st.booleans(),
)
def test_non_positive_landed_price_is_blocked(landed: Decimal, other: Decimal, first: bool) -> None:
    """No comparable pair ever has a landed price at or below zero (#622)."""

    bad, good = _candidate(str(landed)), _candidate(str(other))
    result = can_compare(*((bad, good) if first else (good, bad)), _policy())

    assert isinstance(result, Blocked)
    assert "non_positive_price" in result.reasons


def test_naive_ratio_is_baseline_over_quoted_rounded_half_up() -> None:
    assert naive_ratio(Decimal("48.00"), "USD", Decimal("0.55"), "USD") == Decimal("87")
    assert naive_ratio(Decimal("52.00"), "USD", Decimal("0.55"), "USD") == Decimal("95")
    # Half rounds up, not to even: 5 / 2 = 2.5.
    assert naive_ratio(Decimal("5"), "USD", Decimal("2"), "USD") == Decimal("3")


def test_naive_ratio_is_none_without_two_usable_numbers() -> None:
    assert naive_ratio(None, "USD", Decimal("0.55"), "USD") is None
    assert naive_ratio(Decimal("48.00"), "USD", None, "USD") is None
    assert naive_ratio(Decimal("0"), "USD", Decimal("0.55"), "USD") is None
    assert naive_ratio(Decimal("48.00"), "USD", Decimal("0"), "USD") is None
    assert naive_ratio(Decimal("48.00"), "USD", Decimal("0.55"), "EUR") is None
