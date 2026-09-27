"""Tests for the pure early-payment-discount opportunity detector."""

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from app.rules.detect_terms import InvoiceView, PaymentTerms, detect
from app.rules.savings import pct_of
from app.schemas.contract_constraint import PaymentTermsValue
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

_CRESTLINE_SUPPLIER_ID = UUID(int=1)
_CRESTLINE_CONSTRAINT_ID = UUID(int=2)
_CRESTLINE_CONTRACT_ID = UUID(int=3)
_AS_OF = date(2026, 9, 27)


def _terms(
    *,
    discount_pct: str | None = "2",
    discount_days: int | None = 10,
    net_days: int = 30,
) -> PaymentTerms:
    return PaymentTerms(
        constraint_id=_CRESTLINE_CONSTRAINT_ID,
        contract_id=_CRESTLINE_CONTRACT_ID,
        supplier_id=_CRESTLINE_SUPPLIER_ID,
        net_days=net_days,
        discount_pct=None if discount_pct is None else Decimal(discount_pct),
        discount_days=discount_days,
        clause_text="Net 30, 2% discount if paid within 10 days",
        page=6,
    )


def _invoice(
    index: int,
    issued_at: date,
    paid_at: date | None,
    goods_total: str,
    *,
    currency: str = "USD",
) -> InvoiceView:
    return InvoiceView(
        id=UUID(int=100 + index),
        issued_at=issued_at,
        paid_at=paid_at,
        goods_total_ex_tax=Decimal(goods_total),
        currency=currency,
    )


def test_crestline_three_late_invoices_1920_probable() -> None:
    terms = _terms()
    invoices = [
        _invoice(1, date(2026, 1, 10), date(2026, 2, 7), "32000.00"),  # +28 days
        _invoice(2, date(2026, 3, 10), date(2026, 4, 10), "32000.00"),  # +31 days
        _invoice(3, date(2026, 5, 10), date(2026, 6, 9), "32000.00"),  # +30 days
    ]

    proposal = detect(terms, invoices, as_of=_AS_OF)

    assert proposal is not None
    assert proposal.kind == "terms"
    assert proposal.supplier_id == _CRESTLINE_SUPPLIER_ID
    assert proposal.constraint_id == _CRESTLINE_CONSTRAINT_ID
    assert proposal.late_invoice_ids == (UUID(int=101), UUID(int=102), UUID(int=103))
    assert proposal.eligible_total == Decimal("96000.00")
    assert proposal.identified_savings == Decimal("1920.00")
    assert proposal.currency == "USD"
    assert proposal.confidence == "probable"
    assert proposal.needs_finance_confirmation is True
    assert proposal.assumptions == ("ap_can_pay_within_10_days",)
    assert proposal.calc_text == "2% x 96,000.00 = 1,920.00 USD/yr"


def test_invoice_paid_on_day_10_not_late() -> None:
    terms = _terms()
    invoices = [
        _invoice(1, date(2026, 1, 10), date(2026, 1, 20), "10000.00"),  # exactly day 10
        _invoice(2, date(2026, 3, 10), date(2026, 4, 10), "32000.00"),  # +31 late
        _invoice(3, date(2026, 5, 10), date(2026, 6, 9), "32000.00"),  # +30 late
    ]

    proposal = detect(terms, invoices, as_of=_AS_OF)

    assert proposal is not None
    assert proposal.late_invoice_ids == (UUID(int=102), UUID(int=103))
    assert proposal.eligible_total == Decimal("64000.00")


def test_unpaid_invoice_excluded() -> None:
    terms = _terms()
    invoices = [
        _invoice(1, date(2026, 1, 10), None, "10000.00"),
        _invoice(2, date(2026, 3, 10), date(2026, 4, 10), "32000.00"),
    ]

    assert detect(terms, invoices, as_of=_AS_OF) is None


def test_outside_window_excluded() -> None:
    terms = _terms()
    invoices = [
        _invoice(1, date(2024, 1, 10), date(2024, 2, 7), "32000.00"),  # outside 365d window
        _invoice(2, date(2026, 3, 10), date(2026, 4, 10), "32000.00"),
        _invoice(3, date(2026, 5, 10), date(2026, 6, 9), "32000.00"),
    ]

    proposal = detect(terms, invoices, as_of=_AS_OF, window_days=365)

    assert proposal is not None
    assert proposal.late_invoice_ids == (UUID(int=102), UUID(int=103))


def test_one_late_invoice_none() -> None:
    terms = _terms()
    invoices = [
        _invoice(1, date(2026, 3, 10), date(2026, 4, 10), "32000.00"),  # late
        _invoice(2, date(2026, 5, 10), date(2026, 5, 18), "32000.00"),  # +8 days, on time
    ]

    assert detect(terms, invoices, as_of=_AS_OF) is None


@pytest.mark.parametrize(
    ("discount_pct", "discount_days"),
    [(None, 10), ("2", None), (None, None)],
)
def test_no_discount_terms_none(discount_pct: str | None, discount_days: int | None) -> None:
    terms = _terms(discount_pct=discount_pct, discount_days=discount_days)
    invoices = [
        _invoice(1, date(2026, 3, 10), date(2026, 4, 10), "32000.00"),
        _invoice(2, date(2026, 5, 10), date(2026, 6, 9), "32000.00"),
    ]

    assert detect(terms, invoices, as_of=_AS_OF) is None


def test_payment_terms_value_schema_validation() -> None:
    PaymentTermsValue(net_days=30, discount_pct=Decimal("2"), discount_days=10)

    with pytest.raises(ValidationError):
        PaymentTermsValue(net_days=-1, discount_pct=Decimal("2"), discount_days=10)

    with pytest.raises(ValidationError):
        PaymentTermsValue(net_days=30, discount_pct=Decimal("2"), discount_days=-1)

    with pytest.raises(ValidationError):
        PaymentTermsValue(net_days=30, discount_pct=Decimal("100.01"), discount_days=10)


@given(
    goods_totals=st.lists(
        st.decimals(
            min_value=Decimal("0.01"),
            max_value=Decimal("50000"),
            places=2,
            allow_nan=False,
            allow_infinity=False,
        ),
        min_size=2,
        max_size=6,
    ),
    discount_pct=st.decimals(
        min_value=Decimal("0.01"),
        max_value=Decimal("100"),
        places=2,
        allow_nan=False,
        allow_infinity=False,
    ),
)
def test_property_savings_equals_pct_of_eligible_total_rounded_half_even(
    goods_totals: list[Decimal], discount_pct: Decimal
) -> None:
    terms = _terms(discount_pct=str(discount_pct), discount_days=10)
    invoices = [
        _invoice(
            index,
            _AS_OF - timedelta(days=10 + index * 20),
            _AS_OF - timedelta(days=10 + index * 20 - 28),
            str(total),
        )
        for index, total in enumerate(goods_totals)
    ]

    proposal = detect(terms, invoices, as_of=_AS_OF)

    assert proposal is not None
    eligible_total = sum(goods_totals, Decimal(0))
    assert proposal.eligible_total == eligible_total
    assert proposal.identified_savings == pct_of(eligible_total, discount_pct, "USD")
