"""Shared Pydantic base classes for API schemas."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, PlainSerializer, field_validator

from app.rules.display import price_value


def _has_nul(value: object) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(_has_nul(key) or _has_nul(item) for key, item in value.items())
    if isinstance(value, list | tuple):
        return any(_has_nul(item) for item in value)
    return False


class NulFreeModel(BaseModel):
    """Base for input schemas whose strings reach PostgreSQL as text or JSONB.

    Neither can store NUL (0x00), in a string or in a JSON key (#675); rejecting
    it here turns a raw-SQL 500 into a normal 422.
    """

    @field_validator("*", mode="before")
    @classmethod
    def reject_nul_characters(cls, value: object) -> object:
        if _has_nul(value):
            raise ValueError("text fields cannot contain NUL characters")
        return value


def _storable(value: datetime) -> datetime:
    """Reject a datetime whose UTC instant falls before year 1, e.g. 0001-01-01T00:00+00:01.

    Python parses it, but converting it for a ``timestamptz`` bind overflows,
    which surfaced as a 500 instead of a 422.
    """

    if value.tzinfo is not None:
        try:
            value.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("datetime is out of range") from exc
    return value


# A datetime query parameter that PostgreSQL can compare against a timestamptz.
QueryDatetime = Annotated[datetime, AfterValidator(_storable)]

# Request decimals sized to the Numeric(precision, scale) column they are stored in.
# Unbounded, a value with too many whole digits overflowed the column and one with
# more places than its scale was rounded on insert (5e-324 became 0 under a `> 0`
# check): both were 500s, not 422s. Sign and range limits stay on each field.
Numeric18_6 = Annotated[Decimal, Field(max_digits=18, decimal_places=6)]
Numeric18_8 = Annotated[Decimal, Field(max_digits=18, decimal_places=8)]
Numeric7_4 = Annotated[Decimal, Field(max_digits=7, decimal_places=4)]
Numeric5_2 = Annotated[Decimal, Field(max_digits=5, decimal_places=2)]
Numeric4_3 = Annotated[Decimal, Field(max_digits=4, decimal_places=3)]

# A request integer stored in a PostgreSQL integer column: past 2**31 - 1 the bind
# overflowed and returned a 500 (#675). Lower bounds stay on each field.
Int32 = Annotated[int, Field(le=2_147_483_647)]

# A computed unit price (landed, reference, floor) as the screen shows it: rounded
# to the display price scale only when it carries more places (#620). Prices a
# person typed or a supplier quoted keep plain Decimal so edits round-trip exactly.
DisplayPrice = Annotated[
    Decimal, PlainSerializer(lambda v: str(price_value(v)), return_type=str, when_used="json")
]


__all__ = [
    "DisplayPrice",
    "Int32",
    "NulFreeModel",
    "Numeric4_3",
    "Numeric5_2",
    "Numeric7_4",
    "Numeric18_6",
    "Numeric18_8",
    "QueryDatetime",
]
