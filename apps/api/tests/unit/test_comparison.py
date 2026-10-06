"""Pure helpers of the comparison service."""

from decimal import Decimal
from uuid import uuid4

from app.schemas.compare import CompareNormalized, CompareRow, CompareSupplier
from app.services.comparison import _best

_BASELINE_SUPPLIER = uuid4()


def _row(landed: str) -> CompareRow:
    # Only the fields _best reads; the rest of a row is irrelevant here.
    return CompareRow.model_construct(
        supplier=CompareSupplier.model_construct(id=uuid4(), name="Meridian Supplies"),
        normalized=CompareNormalized.model_construct(landed_unit_price=Decimal(landed)),
        confidence="verified",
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
