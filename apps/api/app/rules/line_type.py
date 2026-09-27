"""Deterministic classification for quote and invoice line descriptions."""

import re
from decimal import Decimal
from enum import StrEnum


class LineType(StrEnum):
    """Classification for a monetary invoice or quote line."""

    GOODS = "goods"
    FREIGHT = "freight"
    DISCOUNT = "discount"
    TAX = "tax"
    OTHER = "other"


_TOKEN = re.compile(r"[a-z0-9%]+", re.IGNORECASE)
_PERCENT = re.compile(r"\b\d+(?:\.\d+)?\s*%")

_KEYWORDS: dict[LineType, frozenset[str]] = {
    LineType.FREIGHT: frozenset({"freight", "shipping", "delivery", "carriage", "handling"}),
    LineType.DISCOUNT: frozenset({"discount", "rebate", "credit", "promo", "promotion"}),
    LineType.TAX: frozenset({"vat", "gst", "tax"}),
    LineType.OTHER: frozenset({"surcharge", "fee", "service"}),
}

# These are intentionally nouns, not a general-purpose product vocabulary. A
# product noun next to "shipping" is ambiguous: it may be a goods description
# with a delivery note, or a freight line that names what is being shipped.
_PRODUCT_NOUNS = frozenset(
    {
        "battery",
        "batteries",
        "bleach",
        "box",
        "cable",
        "carton",
        "case",
        "cleaner",
        "film",
        "glasses",
        "glove",
        "gloves",
        "earplug",
        "earplugs",
        "plugs",
        "label",
        "labels",
        "marker",
        "pallet",
        "paper",
        "product",
        "roll",
        "sacks",
        "soap",
        "tape",
        "tool",
        "towels",
        "toner",
        "widget",
        "widgets",
        "supplies",
        "supply",
    }
)


def _tokens(description: str) -> set[str]:
    return {token.casefold() for token in _TOKEN.findall(description)}


def classify_by_rules(  # noqa: PLR0911, PLR0912 -- conservative signals exit explicitly
    description: str,
    amount: Decimal | None,
    hint: str | LineType | None,
) -> LineType | None:
    """Classify a line when deterministic words and signs make it safe.

    ``hint`` is the extraction hint, never a source of arithmetic. It is used
    only as a tie-free fallback for an otherwise recognizable line; a keyword
    match always wins and conflicting signals return ``None`` for the model.
    """

    if amount is None or not isinstance(amount, Decimal):
        return None
    tokens = _tokens(description)
    matched = {kind for kind, words in _KEYWORDS.items() if tokens & words}

    if LineType.FREIGHT in matched and tokens & _PRODUCT_NOUNS:
        return None
    if LineType.FREIGHT in matched and matched <= {LineType.FREIGHT, LineType.OTHER}:
        matched = {LineType.FREIGHT}
    if len(matched) > 1:
        # A positive VAT credit is a discount, but a line naming both tax and
        # shipping cannot be safely allocated without the model.
        if matched == {LineType.DISCOUNT, LineType.TAX} and amount < 0:
            return LineType.DISCOUNT
        return None
    if matched:
        kind = next(iter(matched))
        if kind is LineType.DISCOUNT:
            if amount < 0 or bool(_PERCENT.search(description)):
                return kind
            return None
        if amount > 0:
            return kind
        return None

    try:
        hinted = LineType(hint) if hint is not None else None
    except ValueError:
        hinted = None
    if hinted is LineType.GOODS:
        return LineType.GOODS if amount > 0 and tokens & _PRODUCT_NOUNS else None
    if hinted is not None:
        if hinted is LineType.DISCOUNT:
            return hinted if amount < 0 else None
        return hinted if amount > 0 else None
    return LineType.GOODS if amount > 0 and tokens & _PRODUCT_NOUNS else None


__all__ = ["classify_by_rules"]
