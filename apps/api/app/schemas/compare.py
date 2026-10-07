"""Typed response schemas for the RFQ / canonical-item comparison screen."""

from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.base import DisplayPrice

CompareStatus = Literal["comparable", "blocked", "pending"]


class CompareSupplier(BaseModel):
    """Supplier identity attached to one comparison row."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class CompareRawQuote(BaseModel):
    """The quote exactly as the supplier wrote it, no adjustment applied."""

    quoted_price: Decimal
    quoted_unit: str
    currency: str
    pack_name: str | None
    pack_qty_claimed: Decimal | None
    tax_included: bool | None
    tax_rate: Decimal | None
    incoterm: str | None
    freight_amount: Decimal | None
    min_quantity: Decimal | None
    payment_terms: str | None


class CompareNormalized(BaseModel):
    """The stored deterministic normalization result for one row.

    Every field is read straight off the stored ``QuoteLine`` row, as the
    normalize job (#231) wrote it: the breakdown that sums to the landed
    price (#639) and the FX rate and date actually used (#514), never
    recomputed against today's rate. The breakdown is ``None`` only on a
    row normalized before it was stored.
    """

    unit_price_ex_tax: DisplayPrice | None
    freight_per_unit: DisplayPrice | None
    discount_per_unit: DisplayPrice | None
    landed_unit_price: DisplayPrice
    currency: str
    fx_rate: Decimal | None
    fx_rate_date: date | None


class CompareAssumption(BaseModel):
    """A non-blocking assumption carried into a comparable result."""

    code: str
    detail: str


class CompareRow(BaseModel):
    """One supplier's quote against the baseline, raw and normalized."""

    supplier: CompareSupplier
    quote_reference: str | None
    raw: CompareRawQuote
    naive_number: Decimal
    naive_saving: Decimal
    # Baseline quoted price over this quoted number, whole, half-up; None when
    # either is missing or zero or the currencies differ (#640).
    naive_ratio: Decimal | None = None
    normalized: CompareNormalized | None
    blocked_reasons: list[str]
    confidence: str | None
    assumptions: list[CompareAssumption]
    delta_pct: Decimal | None
    status: CompareStatus


class CompareInputCell(BaseModel):
    """One supplier's cell in the normalization-inputs table."""

    value: str | None
    resolved: bool


class CompareInputRow(BaseModel):
    """One input fact, with a resolved/unresolved cell per supplier."""

    label: str
    cells: dict[str, CompareInputCell]


class CompareBaseline(BaseModel):
    """The reference price every row is compared against."""

    observation_id: UUID
    price: Decimal
    currency: str
    source_type: str
    source_reference: str
    supplier: CompareSupplier
    observed_at: date
    quantity: Decimal | None


class Comparison(BaseModel):
    """The full comparison screen: baseline, rows, best, and inputs."""

    baseline: CompareBaseline | None
    baseline_reason: str | None
    rows: list[CompareRow]
    best: CompareRow | None
    # "no_cheaper_comparable_quote" when quotes compare but none lands below the baseline.
    best_reason: str | None
    inputs: list[CompareInputRow]
    annual_volume: Decimal
    currency: str
    savings_per_year: Decimal | None


__all__ = [
    "CompareAssumption",
    "CompareBaseline",
    "CompareInputCell",
    "CompareInputRow",
    "CompareNormalized",
    "CompareRawQuote",
    "CompareRow",
    "CompareStatus",
    "CompareSupplier",
    "Comparison",
]
