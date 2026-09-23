"""Extract typed contract clauses while retaining their exact page evidence."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ai.prompts import load as load_prompt
from app.ai.provider import Block, Provider, TrustedText, UntrustedText
from app.integrations.pdf import Page
from app.rules.contract_checks import validate_extraction

_PAGES_PER_REQUEST = 10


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
    model_config = ConfigDict(extra="forbid")

    clause_text: str = Field(min_length=1)
    page: int = Field(gt=0)
    char_start: int = Field(ge=0)
    char_end: int = Field(gt=0)
    confidence: Decimal = Field(ge=0, le=1)


class DatesConstraint(_ExtractedBase):
    kind: Literal["dates"]
    value: DatesValue


class PricingConstraint(_ExtractedBase):
    kind: Literal["pricing"]
    value: PricingValue


class MinVolumeConstraint(_ExtractedBase):
    kind: Literal["min_volume"]
    value: MinVolumeValue


class PaymentTermsConstraint(_ExtractedBase):
    kind: Literal["payment_terms"]
    value: PaymentTermsValue


class RenewalConstraint(_ExtractedBase):
    kind: Literal["renewal"]
    value: RenewalValue


class TerminationConstraint(_ExtractedBase):
    kind: Literal["termination"]
    value: TerminationValue


class ExclusivityConstraint(_ExtractedBase):
    kind: Literal["exclusivity"]
    value: ExclusivityValue


class PriceAdjustmentConstraint(_ExtractedBase):
    kind: Literal["price_adjustment"]
    value: PriceAdjustmentValue


class ConfidentialityConstraint(_ExtractedBase):
    kind: Literal["confidentiality"]
    value: ConfidentialityValue


type ExtractedConstraint = Annotated[
    DatesConstraint
    | PricingConstraint
    | MinVolumeConstraint
    | PaymentTermsConstraint
    | RenewalConstraint
    | TerminationConstraint
    | ExclusivityConstraint
    | PriceAdjustmentConstraint
    | ConfidentialityConstraint,
    Field(discriminator="kind"),
]


class ContractExtraction(BaseModel):
    """A list of explicitly stated facts, each grounded in one page span."""

    model_config = ConfigDict(extra="forbid")

    constraints: list[ExtractedConstraint] = Field(default_factory=list)


async def extract(
    provider: Provider,
    pages: list[Page],
    *,
    case: str | None = None,
    subject: tuple[str, UUID] | None = None,
) -> ContractExtraction:
    """Extract in page-index batches, with each page text kept untrusted."""

    ordered_pages = list(pages)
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
                    TrustedText(
                        text=(
                            f"Page metadata: {page.number}. Character offsets in the next block "
                            "start at zero and refer only to that block."
                        )
                    ),
                    UntrustedText(text=page.text),
                ]
            )
        batch_case = (
            case if len(batches) == 1 or case is None else f"{case}__batch_{batch_index + 1}"
        )
        result = await provider.complete_structured(
            prompt=load_prompt("extract_contract"),
            schema=ContractExtraction,
            user_blocks=blocks,
            subject=subject,
            tier="pro",
            case=batch_case,
        )
        constraints.extend(result.value.constraints)
    extraction = ContractExtraction(constraints=constraints)
    validate_extraction(extraction, {page.number: page.text for page in ordered_pages})
    return extraction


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
