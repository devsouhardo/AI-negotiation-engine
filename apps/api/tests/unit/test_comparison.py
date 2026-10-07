"""Pure helpers of the comparison service."""

from decimal import Decimal
from uuid import uuid4

from app.schemas.compare import CompareNormalized, CompareRawQuote, CompareRow, CompareSupplier
from app.services.comparison import _best

_BASELINE_SUPPLIER = uuid4()


def _row(landed: str) -> CompareRow:
    price = Decimal(landed)
    return CompareRow(
        supplier=CompareSupplier(id=uuid4(), name="Meridian Supplies"),
        quote_reference=None,
        raw=CompareRawQuote(
            quoted_price=price,
            quoted_unit="each",
            currency="USD",
            pack_name=None,
            pack_qty_claimed=None,
            tax_included=False,
            tax_rate=None,
            incoterm="DAP",
            freight_amount=None,
            min_quantity=None,
            payment_terms=None,
        ),
        naive_number=price,
        naive_saving=Decimal(0),
        normalized=CompareNormalized(
            unit_price_ex_tax=None,
            freight_per_unit=None,
            discount_per_unit=None,
            landed_unit_price=price,
            currency="USD",
            fx_rate=None,
            fx_rate_date=None,
        ),
        blocked_reasons=[],
        confidence="verified",
        assumptions=[],
        delta_pct=None,
        status="comparable",
    )


def test_no_best_when_nothing_beats_baseline() -> None:
    """A dearer quote is not a "best" one, and no saving is computed from it (#625)."""

    assert _best([_row("0.488"), _row("0.480")], _BASELINE_SUPPLIER, Decimal("0.480")) is None


def test_best_is_the_cheapest_row_below_baseline() -> None:
    cheaper, cheapest = _row("0.470"), _row("0.450")

    assert (
        _best([_row("0.488"), cheaper, cheapest], _BASELINE_SUPPLIER, Decimal("0.480")) is cheapest
    )
