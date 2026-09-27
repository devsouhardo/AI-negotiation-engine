"""Pure detection of unclaimed early-payment discounts.

An early-payment discount the contract offers but accounts payable never
takes is always a Probable opportunity: it rests on an assumption about the
customer's own payment process that no document proves, so it must always
carry ``needs_finance_confirmation``.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from app.rules.savings import format_money, format_quantity, pct_of

_MIN_ELIGIBLE_INVOICES = 2


@dataclass(frozen=True, slots=True)
class PaymentTerms:
    """A contract's payment-terms clause, as needed to detect unclaimed discounts."""

    constraint_id: UUID
    contract_id: UUID
    supplier_id: UUID
    net_days: int
    discount_pct: Decimal | None
    discount_days: int | None
    clause_text: str
    page: int | None


@dataclass(frozen=True, slots=True)
class InvoiceView:
    """An invoice as seen by the terms detector."""

    id: UUID
    issued_at: date
    paid_at: date | None
    goods_total_ex_tax: Decimal
    currency: str


@dataclass(frozen=True, slots=True)
class TermsProposal:
    """A deterministic proposal to claim an early-payment discount."""

    kind: Literal["terms"]
    supplier_id: UUID
    constraint_id: UUID
    discount_pct: Decimal
    discount_days: int
    late_invoice_ids: tuple[UUID, ...]
    eligible_total: Decimal
    identified_savings: Decimal
    currency: str
    confidence: Literal["probable"]
    needs_finance_confirmation: Literal[True]
    assumptions: tuple[str, ...]
    calc_text: str


def detect(
    terms: PaymentTerms,
    invoices: Sequence[InvoiceView],
    *,
    as_of: date,
    window_days: int = 365,
) -> TermsProposal | None:
    """Return an unclaimed early-payment discount, or None when none is defensible.

    Only invoices paid later than ``discount_days`` after issue, within the
    trailing window, count as evidence the discount is being missed. Day
    ``discount_days`` itself is on time, not late.
    """

    discount_pct = terms.discount_pct
    discount_days = terms.discount_days
    if discount_pct is None or discount_days is None:
        return None

    window_start = as_of - timedelta(days=window_days)
    eligible = [
        invoice
        for invoice in invoices
        if invoice.paid_at is not None
        and window_start < invoice.issued_at <= as_of
        and (invoice.paid_at - invoice.issued_at).days > discount_days
    ]
    if len(eligible) < _MIN_ELIGIBLE_INVOICES:
        return None

    currencies = {invoice.currency for invoice in eligible}
    if len(currencies) > 1:
        return None

    eligible = sorted(eligible, key=lambda invoice: (invoice.issued_at, invoice.id))
    currency = eligible[0].currency
    eligible_total = sum((invoice.goods_total_ex_tax for invoice in eligible), Decimal(0))
    identified_savings = pct_of(eligible_total, discount_pct, currency)

    return TermsProposal(
        kind="terms",
        supplier_id=terms.supplier_id,
        constraint_id=terms.constraint_id,
        discount_pct=discount_pct,
        discount_days=discount_days,
        late_invoice_ids=tuple(invoice.id for invoice in eligible),
        eligible_total=eligible_total,
        identified_savings=identified_savings,
        currency=currency,
        confidence="probable",
        needs_finance_confirmation=True,
        assumptions=(f"ap_can_pay_within_{discount_days}_days",),
        calc_text=(
            f"{format_quantity(discount_pct)}% x {format_money(eligible_total, currency)} = "
            f"{format_money(identified_savings, currency)} {currency}/yr"
        ),
    )


__all__ = ["InvoiceView", "PaymentTerms", "TermsProposal", "detect"]
