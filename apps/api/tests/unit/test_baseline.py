"""Table tests for baseline price selection: invoice, then PO, then catalog."""

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from app.rules.baseline import Baseline, NoBaseline, ObservationView, select
from hypothesis import given
from hypothesis import strategies as st

_AS_OF = date(2026, 9, 5)
_SITE_NEWARK = UUID(int=1)
_SITE_OTHER = UUID(int=2)
_PACK_A = UUID(int=3)
_PACK_B = UUID(int=4)


def _obs(  # noqa: PLR0913 -- one argument per observation fact, matching ObservationView
    *,
    id_: UUID | None = None,
    source_type: str = "invoice",
    observed_at: date = _AS_OF,
    paid: bool = True,
    site_id: UUID | None = _SITE_NEWARK,
    item_pack_id: UUID | None = None,
    normalized_unit_price: Decimal | None = Decimal("1.000000"),
    normalization_status: str = "normalized",
    currency: str = "USD",
) -> ObservationView:
    return ObservationView(
        id=id_ if id_ is not None else uuid4(),
        source_type=source_type,
        observed_at=observed_at,
        paid=paid,
        site_id=site_id,
        item_pack_id=item_pack_id,
        normalized_unit_price=normalized_unit_price,
        normalization_status=normalization_status,
        currency=currency,
    )


def test_gloves_seed_selects_inv_8812_at_0_520() -> None:
    inv_8812 = _obs(observed_at=date(2026, 7, 14), normalized_unit_price=Decimal("0.520"))
    inv_8690 = _obs(observed_at=date(2026, 5, 2), normalized_unit_price=Decimal("0.470"))
    po = _obs(
        source_type="po",
        observed_at=date(2026, 2, 11),
        normalized_unit_price=Decimal("0.470"),
    )
    result = select([inv_8812, inv_8690, po], site_id=_SITE_NEWARK, as_of=_AS_OF)
    assert isinstance(result, Baseline)
    assert result.price == Decimal("0.520")
    assert result.source == "invoice"
    assert result.observed_at == date(2026, 7, 14)
    assert result.observation_id == inv_8812.id


def test_unpaid_invoice_skipped_in_favour_of_paid_older() -> None:
    unpaid_newer = _obs(
        observed_at=date(2026, 8, 1), paid=False, normalized_unit_price=Decimal("9.000000")
    )
    paid_older = _obs(
        observed_at=date(2026, 6, 1), paid=True, normalized_unit_price=Decimal("1.000000")
    )
    result = select([unpaid_newer, paid_older], site_id=_SITE_NEWARK, as_of=_AS_OF)
    assert isinstance(result, Baseline)
    assert result.observation_id == paid_older.id


def test_po_used_when_no_invoice_in_window() -> None:
    po = _obs(
        source_type="po", observed_at=date(2026, 8, 1), normalized_unit_price=Decimal("2.000000")
    )
    result = select([po], site_id=_SITE_NEWARK, as_of=_AS_OF)
    assert isinstance(result, Baseline)
    assert result.source == "po"
    assert result.observation_id == po.id


def test_catalog_used_when_no_invoice_or_po() -> None:
    catalog = _obs(
        source_type="catalog",
        observed_at=date(2026, 8, 1),
        normalized_unit_price=Decimal("3.000000"),
    )
    result = select([catalog], site_id=_SITE_NEWARK, as_of=_AS_OF)
    assert isinstance(result, Baseline)
    assert result.source == "catalog"
    assert result.observation_id == catalog.id


def test_quote_and_csv_never_baseline() -> None:
    quote = _obs(source_type="quote", observed_at=date(2026, 8, 1))
    csv = _obs(source_type="csv", observed_at=date(2026, 8, 1))
    result = select([quote, csv], site_id=_SITE_NEWARK, as_of=_AS_OF)
    assert result == NoBaseline("no_normalized_observation")


def test_outside_window_returns_no_baseline_outside_window() -> None:
    old_invoice = _obs(observed_at=_AS_OF - timedelta(days=181))
    result = select([old_invoice], site_id=_SITE_NEWARK, as_of=_AS_OF)
    assert result == NoBaseline("outside_window")


def test_window_boundary_180_days_inclusive() -> None:
    boundary_invoice = _obs(
        observed_at=_AS_OF - timedelta(days=180), normalized_unit_price=Decimal("5.000000")
    )
    result = select([boundary_invoice], site_id=_SITE_NEWARK, as_of=_AS_OF)
    assert isinstance(result, Baseline)
    assert result.observation_id == boundary_invoice.id


def test_site_mismatch_returns_no_baseline_site_mismatch() -> None:
    other_site = _obs(site_id=_SITE_OTHER, observed_at=date(2026, 8, 1))
    result = select([other_site], site_id=_SITE_NEWARK, as_of=_AS_OF)
    assert result == NoBaseline("site_mismatch")


def test_single_site_tenant_matches_null_site_rows() -> None:
    row = _obs(
        site_id=None, observed_at=date(2026, 8, 1), normalized_unit_price=Decimal("6.000000")
    )
    result = select([row], site_id=None, as_of=_AS_OF)
    assert isinstance(result, Baseline)
    assert result.observation_id == row.id


def test_same_pack_preferred_over_newer_other_pack() -> None:
    same_pack_older = _obs(
        observed_at=date(2026, 6, 1),
        item_pack_id=_PACK_A,
        normalized_unit_price=Decimal("1.100000"),
    )
    other_pack_newer = _obs(
        observed_at=date(2026, 8, 1),
        item_pack_id=_PACK_B,
        normalized_unit_price=Decimal("1.900000"),
    )
    result = select(
        [same_pack_older, other_pack_newer],
        site_id=_SITE_NEWARK,
        as_of=_AS_OF,
        item_pack_id=_PACK_A,
    )
    assert isinstance(result, Baseline)
    assert result.observation_id == same_pack_older.id
    assert result.assumptions == ()


def test_other_pack_used_with_assumption_when_no_same_pack() -> None:
    other_pack = _obs(
        item_pack_id=_PACK_B,
        observed_at=date(2026, 8, 1),
        normalized_unit_price=Decimal("2.500000"),
    )
    result = select([other_pack], site_id=_SITE_NEWARK, as_of=_AS_OF, item_pack_id=_PACK_A)
    assert isinstance(result, Baseline)
    assert result.observation_id == other_pack.id
    assert result.assumptions == ("baseline_pack_differs",)


def test_unnormalized_newer_row_skipped() -> None:
    unresolved_newer = _obs(
        observed_at=date(2026, 8, 20),
        normalization_status="unresolved",
        normalized_unit_price=None,
    )
    normalized_older = _obs(observed_at=date(2026, 7, 1), normalized_unit_price=Decimal("1.200000"))
    result = select([unresolved_newer, normalized_older], site_id=_SITE_NEWARK, as_of=_AS_OF)
    assert isinstance(result, Baseline)
    assert result.observation_id == normalized_older.id


def test_future_observation_after_as_of_ignored() -> None:
    future = _obs(observed_at=_AS_OF + timedelta(days=5), normalized_unit_price=Decimal("9.999999"))
    past = _obs(observed_at=date(2026, 7, 1), normalized_unit_price=Decimal("1.300000"))
    result = select([future, past], site_id=_SITE_NEWARK, as_of=_AS_OF)
    assert isinstance(result, Baseline)
    assert result.observation_id == past.id


def test_tie_same_date_stable_by_id() -> None:
    low_id = UUID(int=100)
    high_id = UUID(int=200)
    row_high = _obs(
        id_=high_id, observed_at=date(2026, 8, 1), normalized_unit_price=Decimal("1.000000")
    )
    row_low = _obs(
        id_=low_id, observed_at=date(2026, 8, 1), normalized_unit_price=Decimal("2.000000")
    )
    result = select([row_high, row_low], site_id=_SITE_NEWARK, as_of=_AS_OF)
    assert isinstance(result, Baseline)
    assert result.observation_id == low_id


_observation_strategy = st.builds(
    ObservationView,
    id=st.uuids(),
    source_type=st.sampled_from(["invoice", "po", "quote", "catalog", "csv"]),
    observed_at=st.dates(min_value=date(2025, 1, 1), max_value=date(2027, 1, 1)),
    paid=st.booleans(),
    site_id=st.sampled_from([None, _SITE_NEWARK, _SITE_OTHER]),
    item_pack_id=st.sampled_from([None, _PACK_A, _PACK_B]),
    normalized_unit_price=st.one_of(
        st.none(),
        st.decimals(min_value=Decimal("0.01"), max_value=Decimal("1000"), places=6),
    ),
    normalization_status=st.sampled_from(["pending", "normalized", "unresolved"]),
    currency=st.just("USD"),
)


@given(observations=st.lists(_observation_strategy, max_size=8))
def test_property_result_is_always_an_input_row(observations: list[ObservationView]) -> None:
    result = select(observations, site_id=_SITE_NEWARK, as_of=_AS_OF, item_pack_id=_PACK_A)
    if isinstance(result, Baseline):
        matches = [o for o in observations if o.id == result.observation_id]
        assert len(matches) == 1
        assert matches[0].normalized_unit_price == result.price
