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
    confidence: float = Field(ge=0, le=1)
    quoted_span: str | None = None


__all__ = ["PingResponse", "ReplyClassification"]
