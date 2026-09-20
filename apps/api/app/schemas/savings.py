"""Typed savings-event API schemas.

No savings router exists yet, but the shape a future PATCH endpoint would
accept is fixed here so it is provably illegal to write: ``extra="forbid"``
plus the field allowlist below means a payload naming ``realized_price``,
``realized_savings``, ``realized_at``, or ``status`` is a Pydantic
``ValidationError`` before any handler runs -- the request body a real
endpoint would reject with a 422 (CLAUDE.md golden rule 2, issue #264 Don't).
"""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class SavingsEventPatch(BaseModel):
    """The only fields a human may ever adjust on a savings event by hand."""

    model_config = ConfigDict(extra="forbid")

    target_price: Decimal | None = None


__all__ = ["SavingsEventPatch"]
