"""The shape a model may propose for a quote or invoice: strings, spans, no numbers.

Every monetary or quantity field is the text as written on the page, never a
number the model computed; ``app.rules.quote_checks`` proves each one appears
in its evidence span before ``Decimal`` is ever built from it (golden rules 2
and 6). The schema lives here rather than under ``app/ai`` so the pure checks
in ``app/rules`` can share it without importing the model layer.
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

QuotedUnit = Literal["each", "box", "case", "roll", "L", "kg", "pack", "other"]
TaxIncluded = Literal["true", "false", "unknown"]
LineTypeHint = Literal["goods", "freight", "discount", "tax", "other"]

# Header fields a line inherits when it leaves them null ("unknown" for tax_included).
HEADER_FALLBACK_FIELDS = (
    "currency",
    "incoterm",
    "payment_terms",
    "tax_included",
    "tax_rate",
    "freight_amount",
    "min_quantity",
)
# Header fields whose value must appear, as a number, inside a header span.
NUMERIC_HEADER_FIELDS = ("tax_rate", "freight_amount", "min_quantity")
# Line fields whose value must appear, as a number, inside an evidence span.
NUMERIC_LINE_FIELDS = (
    "quoted_price",
    "pack_quantity",
    "quantity",
    "min_quantity",
    "line_total",
    "tax_rate",
    "freight_amount",
    "discount_amount",
    "discount_pct",
)


@dataclass(frozen=True, slots=True)
class PageText:
    """One page of untrusted document text, numbered from 1."""

    number: int
    text: str


class SpanRef(BaseModel):
    """Where on the page a value was read: offsets plus the text at them."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(ge=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    quoted_text: str = Field(min_length=1)


class FieldSpan(BaseModel):
    """A span for one named field that was read outside its line's own row."""

    model_config = ConfigDict(extra="forbid")

    field: str = Field(min_length=1)
    span: SpanRef


class ExtractedLine(BaseModel):
    """One priced line exactly as the supplier wrote it."""

    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1)
    supplier_sku: str | None = None
    quoted_price: str = Field(min_length=1)
    quoted_unit: QuotedUnit | None = None
    pack_description: str | None = None
    pack_quantity: str | None = None
    quantity: str | None = None
    min_quantity: str | None = None
    line_total: str | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    tax_included: TaxIncluded = "unknown"
    tax_rate: str | None = None
    freight_amount: str | None = None
    discount_amount: str | None = None
    discount_pct: str | None = None
    line_type: LineTypeHint = "goods"
    incoterm: str | None = None
    payment_terms: str | None = None
    effective_date: str | None = None
    valid_until: str | None = None
    site_hint: str | None = None
    confidence: int = Field(ge=0, le=100)
    evidence: SpanRef
    field_spans: list[FieldSpan] = Field(default_factory=list)
    _meta: dict[str, object] = PrivateAttr(default_factory=dict)

    @property
    def meta(self) -> dict[str, object]:
        """Application provenance kept outside the model's supplier-facing schema."""

        return self._meta

    @meta.setter
    def meta(self, value: dict[str, object]) -> None:
        self._meta = dict(value)


class _Header(BaseModel):
    """Facts stated once for the whole document; a line inherits them when it is silent."""

    model_config = ConfigDict(extra="forbid")

    supplier_name: str | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    incoterm: str | None = None
    payment_terms: str | None = None
    tax_included: TaxIncluded = "unknown"
    tax_rate: str | None = None
    freight_amount: str | None = None
    min_quantity: str | None = None
    header_spans: list[FieldSpan] = Field(default_factory=list)
    lines: list[ExtractedLine]


class QuoteExtraction(_Header):
    """A supplier quote: header facts plus its priced lines."""

    quote_reference: str | None = None
    quote_date: str | None = None
    valid_until: str | None = None


class InvoiceExtraction(_Header):
    """A supplier invoice: the same lines under invoice identity fields."""

    invoice_number: str | None = None
    issued_at: str | None = None
    due_at: str | None = None


type Extraction = QuoteExtraction | InvoiceExtraction


def effective(line: ExtractedLine, extraction: Extraction, field: str) -> object:
    """The line's value for ``field``, or the header's when the line leaves it unset."""

    value = getattr(line, field)
    if field not in HEADER_FALLBACK_FIELDS:
        return value
    if value is None or (field == "tax_included" and value == "unknown"):
        return getattr(extraction, field)
    return value


__all__ = [
    "HEADER_FALLBACK_FIELDS",
    "NUMERIC_HEADER_FIELDS",
    "NUMERIC_LINE_FIELDS",
    "ExtractedLine",
    "Extraction",
    "FieldSpan",
    "InvoiceExtraction",
    "PageText",
    "QuoteExtraction",
    "SpanRef",
    "effective",
]
