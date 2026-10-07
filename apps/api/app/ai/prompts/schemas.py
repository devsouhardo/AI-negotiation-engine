"""Structured-output schemas used by registry-owned prompts."""

from typing import Literal

from pydantic import BaseModel, Field


class PingResponse(BaseModel):
    """Response from the provider connectivity prompt."""

    reply: str


class ReplyClassification(BaseModel):
    """A supplier reply's classification and its written evidence.

    Every price the model reports is a string quoted from the supplier's own
    text, never a number it computed: ``app/rules/reply_checks.py`` is the
    only place a ``Decimal`` is derived from it.
    """

    kind: Literal["accept", "counter", "reject", "other"]
    counter_price: str | None = None
    currency: str | None = None
    terms_days: int | None = None
    incoterm: str | None = None
    tax_included: bool | None = None
    confidence: float = Field(ge=0, le=1)
    quoted_span: str | None = None


ClaimOperation = Literal["landed_price", "savings", "percentage"]


class Claim(BaseModel):
    """One factual statement inside a drafted ask, tied to the evidence it came from.

    ``evidence_id`` names one of the ``[E-<id>]`` items the prompt listed --
    never a number the model computed on its own: ``app/rules/draft_checks.py``
    is the only place that is verified.
    """

    text: str
    evidence_id: str
    number: str | None = None
    kind: Literal["quoted", "derived", "target"]
    # An operation is only a selector. The conversion service supplies every
    # input, currency and verification setting from typed evidence.
    operation: ClaimOperation | None = None


class Draft(BaseModel):
    """The model's structured draft ask: subject, body and every claim in it."""

    subject: str
    body: str
    claims: list[Claim] = Field(default_factory=list)


class RfqWording(BaseModel):
    """One polite paragraph rephrasing the buyer's RFQ notes, with no number of its own.

    ``app/rules/rfq_wording_checks.py`` is what verifies that: every digit
    sequence in ``body`` must already be in the notes the model was given.
    """

    body: str


__all__ = [
    "Claim",
    "ClaimOperation",
    "Draft",
    "PingResponse",
    "ReplyClassification",
    "RfqWording",
]
