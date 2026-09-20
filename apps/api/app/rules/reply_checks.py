"""Deterministic checks on an AI-extracted supplier reply classification.

The model in ``app/ai/classify_reply.py`` only ever proposes a ``kind`` and a
handful of strings quoted from the supplier's email; every function here
re-derives whether those strings are usable evidence without trusting the
model's own arithmetic (golden rule 2 and 6). A counter or accept with any
failing reason must never reach the negotiation FSM as a classified event --
the caller routes it to review instead.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from app.rules.fx import FxUnavailable
from app.rules.normalize import FxFn

_ACCEPT_TOLERANCE_PCT = Decimal("0.005")
_PRICE_CLEAN = re.compile(r"[^0-9.\-]")


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Whether a classification's numeric claims survive deterministic review."""

    ok: bool
    reasons: tuple[str, ...]


def parse_counter_price(raw: str | None) -> Decimal | None:
    """Parse a model-reported price string as a positive ``Decimal``, or ``None``."""

    if raw is None:
        return None
    cleaned = _PRICE_CLEAN.sub("", raw.strip())
    if not cleaned:
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0:
        return None
    return value


def _quoted(raw: str | None, span: str | None) -> bool:
    """Whether ``raw`` (as the model wrote it, or as its bare digits) is in ``span``."""

    if not raw or not span:
        return False
    if raw.strip() in span:
        return True
    digits = _PRICE_CLEAN.sub("", raw.strip())
    return bool(digits) and digits in span


def check_counter(  # noqa: PLR0913 -- every input is an independent check dimension
    *,
    counter_price: str | None,
    quoted_span: str | None,
    currency: str,
    negotiation_currency: str,
    fx: FxFn,
    on_date: date,
) -> CheckResult:
    """Verify a proposed counter price parses, is quoted, and has usable currency."""

    reasons: list[str] = []
    if parse_counter_price(counter_price) is None:
        reasons.append("counter_price_unparseable")
    if not _quoted(counter_price, quoted_span):
        reasons.append("counter_price_not_quoted")
    if currency.upper() != negotiation_currency.upper():
        try:
            fx(Decimal("1"), currency, negotiation_currency, on_date)
        except FxUnavailable:
            reasons.append("currency_unconvertible")
    return CheckResult(ok=not reasons, reasons=tuple(reasons))


def _within_tolerance(price: Decimal, reference: Decimal) -> bool:
    if reference == 0:
        return price == 0
    return abs(price - reference) / reference <= _ACCEPT_TOLERANCE_PCT


def check_accept(
    *,
    accepted_price: str | None,
    quoted_span: str | None,
    target_price: Decimal | None,
    last_counter_price: Decimal | None,
) -> CheckResult:
    """Verify an acceptance quotes a written price within 0.5% of a known reference."""

    reasons: list[str] = []
    price = parse_counter_price(accepted_price)
    if not quoted_span:
        reasons.append("accept_missing_quoted_span")
    if price is None:
        reasons.append("accept_price_missing")
    elif not _quoted(accepted_price, quoted_span):
        reasons.append("accept_price_not_quoted")
    references = [value for value in (target_price, last_counter_price) if value is not None]
    if price is not None and not reasons:
        if not references:
            reasons.append("accept_no_reference_price")
        elif not any(_within_tolerance(price, reference) for reference in references):
            reasons.append("accept_price_mismatch")
    return CheckResult(ok=not reasons, reasons=tuple(reasons))


__all__ = ["CheckResult", "check_accept", "check_counter", "parse_counter_price"]
