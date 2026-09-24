"""Shared Pydantic base classes for API schemas."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, field_validator


class NulFreeModel(BaseModel):
    """Base for input schemas whose string fields reach PostgreSQL as text.

    PostgreSQL text columns cannot store NUL (0x00); rejecting it here turns
    a raw-SQL 500 into a normal 422.
    """

    @field_validator("*", mode="before")
    @classmethod
    def reject_nul_characters(cls, value: object) -> object:
        if isinstance(value, str) and "\x00" in value:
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


__all__ = ["NulFreeModel", "QueryDatetime"]
