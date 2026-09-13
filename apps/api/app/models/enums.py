"""Shared enumerations used by procurement ledger aggregates."""

from enum import StrEnum


class LineType(StrEnum):
    """Classification for a monetary invoice or quote line."""

    GOODS = "goods"
    FREIGHT = "freight"
    DISCOUNT = "discount"
    TAX = "tax"
    OTHER = "other"


__all__ = ["LineType"]
