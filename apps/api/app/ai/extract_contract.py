"""Extract typed contract clauses while retaining their exact page evidence."""

import re
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ai.prompts import load as load_prompt
from app.ai.provider import Block, Provider, TrustedText, UntrustedText
from app.integrations.pdf import Page

_PAGES_PER_REQUEST = 10
# Matches app/ai/extract_quote.py's MAX_OUTPUT_TOKENS: the 4096 default leaves too
# little room once the model's own thinking tokens are counted against it, and
# truncates before finishing even a one-clause contract's JSON.
MAX_OUTPUT_TOKENS = 16384
# Matches app/ai/extract_quote.py's THINKING_BUDGET: uncapped thinking eats the
# output budget above and truncates the answer (#760).
THINKING_BUDGET = 2048
_WHITESPACE = re.compile(r"\s+")


class _Value(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DatesValue(_Value):
    effective_at: date | None = None
    expires_at: date | None = None


class PricingValue(_Value):
    type: Literal["fixed", "quote_based", "rate_card"]
    notes: str | None = None


class MinVolumeValue(_Value):
    amount: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    period: Literal["year", "month"]

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value


class PaymentTermsValue(_Value):
    net_days: int = Field(ge=0)
    discount_pct: Decimal | None = None
    discount_days: int | None = Field(default=None, ge=0)


class RenewalValue(_Value):
    auto: bool
    term_months: int | None = Field(default=None, ge=1)
    notice_days: int | None = None


class TerminationValue(_Value):
    notice_days: int
    for_convenience: bool


class ExclusivityValue(_Value):
    exclusive: bool
    scope: str | None = None


class PriceAdjustmentValue(_Value):
    cap_pct: Decimal | None = None
    index: str | None = None
    frequency: str | None = None


class ConfidentialityValue(_Value):
    restricts_price_disclosure: bool
    clause_ref: str | None = None


class _ExtractedBase(BaseModel):
    """Fields the model reports for a clause.

    char_start/char_end are deliberately absent: a model is bad at counting
    characters, so offsets are derived in code from clause_text against the
    page text (see _find_span), never trusted from the model (golden rule 6).
    """

    model_config = ConfigDict(extra="forbid")

    clause_text: str = Field(min_length=1)
    # ge, not gt: gt/lt render as JSON Schema exclusiveMinimum/Maximum, which
    # google-genai's Schema type has no field for and rejects outright (same
    # extra="forbid" issue as the discriminator above); ge=1 is equivalent for
    # a positive int.
    page: int = Field(ge=1)
    confidence: Decimal = Field(ge=0, le=1)


class _DatesConstraintIn(_ExtractedBase):
    kind: Literal["dates"]
    value: DatesValue


class _PricingConstraintIn(_ExtractedBase):
    kind: Literal["pricing"]
    value: PricingValue


class _MinVolumeConstraintIn(_ExtractedBase):
    kind: Literal["min_volume"]
    value: MinVolumeValue


class _PaymentTermsConstraintIn(_ExtractedBase):
    kind: Literal["payment_terms"]
    value: PaymentTermsValue


class _RenewalConstraintIn(_ExtractedBase):
    kind: Literal["renewal"]
    value: RenewalValue


class _TerminationConstraintIn(_ExtractedBase):
    kind: Literal["termination"]
    value: TerminationValue


class _ExclusivityConstraintIn(_ExtractedBase):
    kind: Literal["exclusivity"]
    value: ExclusivityValue


class _PriceAdjustmentConstraintIn(_ExtractedBase):
    kind: Literal["price_adjustment"]
    value: PriceAdjustmentValue


class _ConfidentialityConstraintIn(_ExtractedBase):
    kind: Literal["confidentiality"]
    value: ConfidentialityValue


# Not a discriminated union, for the same reason as ExtractedConstraint below:
# google-genai's Schema type rejects JSON Schema's oneOf + discriminator.
type _IncomingConstraint = (
    _DatesConstraintIn
    | _PricingConstraintIn
    | _MinVolumeConstraintIn
    | _PaymentTermsConstraintIn
    | _RenewalConstraintIn
    | _TerminationConstraintIn
    | _ExclusivityConstraintIn
    | _PriceAdjustmentConstraintIn
    | _ConfidentialityConstraintIn
)


class _IncomingExtraction(BaseModel):
    """The schema actually sent to and parsed from the model: no offsets."""

    model_config = ConfigDict(extra="forbid")

    constraints: list[_IncomingConstraint] = Field(default_factory=list)


class DatesConstraint(_DatesConstraintIn):
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)


class PricingConstraint(_PricingConstraintIn):
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)


class MinVolumeConstraint(_MinVolumeConstraintIn):
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)


class PaymentTermsConstraint(_PaymentTermsConstraintIn):
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)


class RenewalConstraint(_RenewalConstraintIn):
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)


class TerminationConstraint(_TerminationConstraintIn):
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)


class ExclusivityConstraint(_ExclusivityConstraintIn):
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)


class PriceAdjustmentConstraint(_PriceAdjustmentConstraintIn):
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)


class ConfidentialityConstraint(_ConfidentialityConstraintIn):
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)


# Not a discriminated union (no Field(discriminator=...)): Pydantic would render
# that as JSON Schema's oneOf + discriminator, which google-genai's Schema type
# has no field for (only any_of) and rejects outright under its extra="forbid"
# config. A plain union renders as anyOf, which Gemini's structured output
# supports, and Pydantic still disambiguates members on their `kind` Literal.
type ExtractedConstraint = (
    DatesConstraint
    | PricingConstraint
    | MinVolumeConstraint
    | PaymentTermsConstraint
    | RenewalConstraint
    | TerminationConstraint
    | ExclusivityConstraint
    | PriceAdjustmentConstraint
    | ConfidentialityConstraint
)


class ContractExtraction(BaseModel):
    """A list of explicitly stated facts, each grounded in one page span."""

    model_config = ConfigDict(extra="forbid")

    constraints: list[ExtractedConstraint] = Field(default_factory=list)


_FINAL_BY_KIND: dict[str, type[ExtractedConstraint]] = {
    "dates": DatesConstraint,
    "pricing": PricingConstraint,
    "min_volume": MinVolumeConstraint,
    "payment_terms": PaymentTermsConstraint,
    "renewal": RenewalConstraint,
    "termination": TerminationConstraint,
    "exclusivity": ExclusivityConstraint,
    "price_adjustment": PriceAdjustmentConstraint,
    "confidentiality": ConfidentialityConstraint,
}


def _find_span(clause_text: str, page_text: str) -> tuple[int, int]:
    """The clause's true offsets in page_text; refuse rather than guess (golden rule 6).

    Tries an exact substring first, then a whitespace-tolerant search (the
    model may join lines or re-space a quote); a clause not on the page at
    all is rejected the same way a bad model-reported span always was.
    """

    start = page_text.find(clause_text)
    if start != -1:
        return start, start + len(clause_text)
    wanted = _WHITESPACE.sub(" ", clause_text).strip()
    if wanted:
        pattern = r"\s+".join(re.escape(part) for part in wanted.split(" "))
        match = re.search(pattern, page_text)
        if match is not None:
            return match.start(), match.end()
    raise ValueError("clause span does not match the supplied page text")


async def extract(
    provider: Provider,
    pages: list[Page],
    *,
    case: str | None = None,
    subject: tuple[str, UUID] | None = None,
) -> ContractExtraction:
    """Extract in page-index batches, with each page text kept untrusted."""

    ordered_pages = list(pages)
    page_texts = {page.number: page.text for page in ordered_pages}
    constraints: list[ExtractedConstraint] = []
    batches = [
        ordered_pages[index : index + _PAGES_PER_REQUEST]
        for index in range(0, len(ordered_pages), _PAGES_PER_REQUEST)
    ]
    for batch_index, batch in enumerate(batches):
        blocks: list[Block] = []
        for page in batch:
            blocks.extend(
                [
                    TrustedText(text=f"Page metadata: {page.number}."),
                    UntrustedText(text=page.text),
                ]
            )
        batch_case = (
            case if len(batches) == 1 or case is None else f"{case}__batch_{batch_index + 1}"
        )
        result = await provider.complete_structured(
            prompt=load_prompt("extract_contract"),
            schema=_IncomingExtraction,
            user_blocks=blocks,
            subject=subject,
            tier="pro",
            max_output_tokens=MAX_OUTPUT_TOKENS,
            thinking_budget=THINKING_BUDGET,
            case=batch_case,
        )
        for incoming in result.value.constraints:
            page_text = page_texts.get(incoming.page)
            if page_text is None:
                raise ValueError(f"constraint page {incoming.page} is not available")
            char_start, char_end = _find_span(incoming.clause_text, page_text)
            final_cls = _FINAL_BY_KIND[incoming.kind]
            constraints.append(
                final_cls(
                    **incoming.model_dump(exclude={"clause_text"}),
                    clause_text=page_text[char_start:char_end],
                    char_start=char_start,
                    char_end=char_end,
                )
            )
    return ContractExtraction(constraints=constraints)


__all__ = [
    "ConfidentialityConstraint",
    "ContractExtraction",
    "DatesConstraint",
    "ExclusivityConstraint",
    "ExtractedConstraint",
    "MinVolumeConstraint",
    "PaymentTermsConstraint",
    "PriceAdjustmentConstraint",
    "PricingConstraint",
    "RenewalConstraint",
    "TerminationConstraint",
    "extract",
]
