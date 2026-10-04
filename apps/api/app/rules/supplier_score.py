"""Pure, deterministic supplier-score rules."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from typing import cast

_ZERO = Decimal("0")
_ONE = Decimal("1")
_HUNDRED = Decimal("100")
_PRICE_CEILING = Decimal("1.3")
_RESPONSE_START = Decimal("2")
_RESPONSE_END = Decimal("14")
_DEFAULT_PRICE_WEIGHT = Decimal("35")
_DEFAULT_ACCURACY_WEIGHT = Decimal("20")
_DEFAULT_RESPONSIVENESS_WEIGHT = Decimal("15")
_DEFAULT_COMPLIANCE_WEIGHT = Decimal("10")
_DEFAULT_RELIABILITY_WEIGHT = Decimal("15")
_DEFAULT_QUOTE_DISCIPLINE_WEIGHT = Decimal("5")

type ComponentScore = int | None


def _as_decimal(value: object, field: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int) and not isinstance(value, bool):
        result = Decimal(value)
    else:
        raise TypeError(f"{field} must be a Decimal or None")
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


@dataclass(frozen=True, slots=True, init=False)
class ScoreInputs:
    """Aggregated raw metrics used by the score formula.

    ``price_ratio`` is the supplier's normalized price divided by the median
    normalized price for the same canonical item. ``mismatch_rate`` is the
    fraction of invoice/PO line pairs outside the one-percent tolerance.
    ``response_days`` is the average elapsed time from RFQ sent to quote
    received, and ``open_contract_breaches`` is the count of open breaches.
    Score v2 adds ``not_honoured_rate``, the fraction of agreed prices a later
    invoice or PO did not honour, and ``expired_quote_rate``, the fraction of
    quotes whose validity ran out before the RFQ was decided.

    The shorter aliases are accepted because they make fixed-input callers
    easier to read while the persisted/query-facing names remain explicit.
    """

    price_ratio: Decimal | None
    mismatch_rate: Decimal | None
    response_days: Decimal | None
    open_contract_breaches: Decimal | None
    not_honoured_rate: Decimal | None
    expired_quote_rate: Decimal | None

    def __init__(  # noqa: PLR0912, PLR0913 -- aliases preserve the small public rule API
        self,
        price_ratio: Decimal | int | None = None,
        mismatch_rate: Decimal | int | None = None,
        response_days: Decimal | int | None = None,
        open_contract_breaches: Decimal | int | None = None,
        *,
        price: Decimal | int | None = None,
        normalized_price: Decimal | int | None = None,
        category_median: Decimal | int | None = None,
        accuracy: Decimal | int | None = None,
        accuracy_mismatch_rate: Decimal | int | None = None,
        responsiveness: Decimal | int | None = None,
        responsiveness_days: Decimal | int | None = None,
        compliance: Decimal | int | None = None,
        compliance_breaches: Decimal | int | None = None,
        not_honoured_rate: Decimal | int | None = None,
        expired_quote_rate: Decimal | int | None = None,
    ) -> None:
        """Build metrics, with concise aliases for the public rule contract."""

        if price is not None:
            if price_ratio is not None:
                raise TypeError("price and price_ratio are mutually exclusive")
            price_ratio = price
        if normalized_price is not None or category_median is not None:
            if price_ratio is not None or price is not None:
                raise TypeError("price and normalized price inputs are mutually exclusive")
            if normalized_price is None or category_median is None:
                price_ratio = None
            else:
                normalized = _as_decimal(normalized_price, "normalized_price")
                median = _as_decimal(category_median, "category_median")
                if normalized is None or median is None or median <= _ZERO:
                    price_ratio = None
                else:
                    price_ratio = normalized / median
        if accuracy is not None:
            if mismatch_rate is not None:
                raise TypeError("accuracy and mismatch_rate are mutually exclusive")
            mismatch_rate = accuracy
        if accuracy_mismatch_rate is not None:
            if mismatch_rate is not None or accuracy is not None:
                raise TypeError("accuracy aliases are mutually exclusive")
            mismatch_rate = accuracy_mismatch_rate
        if responsiveness is not None:
            if response_days is not None:
                raise TypeError("responsiveness and response_days are mutually exclusive")
            response_days = responsiveness
        if responsiveness_days is not None:
            if response_days is not None or responsiveness is not None:
                raise TypeError("responsiveness aliases are mutually exclusive")
            response_days = responsiveness_days
        if compliance is not None:
            if open_contract_breaches is not None:
                raise TypeError("compliance and open_contract_breaches are mutually exclusive")
            open_contract_breaches = compliance
        if compliance_breaches is not None:
            if open_contract_breaches is not None or compliance is not None:
                raise TypeError("compliance aliases are mutually exclusive")
            open_contract_breaches = compliance_breaches

        object.__setattr__(self, "price_ratio", _as_decimal(price_ratio, "price_ratio"))
        object.__setattr__(self, "mismatch_rate", _as_decimal(mismatch_rate, "mismatch_rate"))
        object.__setattr__(self, "response_days", _as_decimal(response_days, "response_days"))
        object.__setattr__(
            self,
            "open_contract_breaches",
            _as_decimal(open_contract_breaches, "open_contract_breaches"),
        )
        object.__setattr__(
            self, "not_honoured_rate", _as_decimal(not_honoured_rate, "not_honoured_rate")
        )
        object.__setattr__(
            self, "expired_quote_rate", _as_decimal(expired_quote_rate, "expired_quote_rate")
        )


@dataclass(frozen=True, slots=True, init=False)
class Weights:
    """Tenant-visible component weights, defaulting to the v2 formula."""

    price: Decimal
    accuracy: Decimal
    responsiveness: Decimal
    compliance: Decimal
    reliability: Decimal
    quote_discipline: Decimal

    def __init__(  # noqa: PLR0913 -- one keyword per score component
        self,
        price: Decimal | int = _DEFAULT_PRICE_WEIGHT,
        accuracy: Decimal | int = _DEFAULT_ACCURACY_WEIGHT,
        responsiveness: Decimal | int = _DEFAULT_RESPONSIVENESS_WEIGHT,
        compliance: Decimal | int = _DEFAULT_COMPLIANCE_WEIGHT,
        *,
        reliability: Decimal | int = _DEFAULT_RELIABILITY_WEIGHT,
        quote_discipline: Decimal | int = _DEFAULT_QUOTE_DISCIPLINE_WEIGHT,
    ) -> None:
        values = {
            "price": _as_decimal(price, "price weight"),
            "accuracy": _as_decimal(accuracy, "accuracy weight"),
            "responsiveness": _as_decimal(responsiveness, "responsiveness weight"),
            "compliance": _as_decimal(compliance, "compliance weight"),
            "reliability": _as_decimal(reliability, "reliability weight"),
            "quote_discipline": _as_decimal(quote_discipline, "quote_discipline weight"),
        }
        for name, value in values.items():
            if value is None or value < _ZERO:
                raise ValueError(f"{name} weight must be non-negative")
            object.__setattr__(self, name, value)


@dataclass(frozen=True, slots=True)
class ScoreResult:
    """A rounded score, its component scores, and machine-readable reasons."""

    score: int | None
    components: dict[str, ComponentScore]
    reasons: list[str]

    @property
    def component_scores(self) -> dict[str, ComponentScore]:
        """Alias used by consumers that call the component map score values."""

        return self.components


def _clamp(value: Decimal) -> Decimal:
    return max(_ZERO, min(_HUNDRED, value))


def _price_score(ratio: Decimal) -> Decimal:
    if ratio <= _ONE:
        return _HUNDRED
    return _clamp((_PRICE_CEILING - ratio) / (_PRICE_CEILING - _ONE) * _HUNDRED)


def _accuracy_score(mismatch_rate: Decimal) -> Decimal:
    return _clamp(_HUNDRED - mismatch_rate * _HUNDRED)


def _responsiveness_score(response_days: Decimal) -> Decimal:
    if response_days < _RESPONSE_START:
        return _HUNDRED
    if response_days > _RESPONSE_END:
        return _ZERO
    return _clamp((_RESPONSE_END - response_days) / (_RESPONSE_END - _RESPONSE_START) * _HUNDRED)


def _compliance_score(open_contract_breaches: Decimal) -> Decimal:
    return _clamp(_HUNDRED - open_contract_breaches * Decimal("20"))


def _rate_score(rate: Decimal) -> Decimal:
    """A failure fraction as a 0-100 component: 0% failures is 100."""

    return _clamp(_HUNDRED - rate * _HUNDRED)


def _rounded(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_EVEN))


def weights_from(value: Weights | Mapping[str, object]) -> Weights:
    """Weights from a stored mapping; a missing key takes its default weight."""

    if isinstance(value, Weights):
        return value
    return Weights(
        price=cast("Decimal | int", value.get("price", _DEFAULT_PRICE_WEIGHT)),
        accuracy=cast("Decimal | int", value.get("accuracy", _DEFAULT_ACCURACY_WEIGHT)),
        responsiveness=cast(
            "Decimal | int", value.get("responsiveness", _DEFAULT_RESPONSIVENESS_WEIGHT)
        ),
        compliance=cast("Decimal | int", value.get("compliance", _DEFAULT_COMPLIANCE_WEIGHT)),
        reliability=cast("Decimal | int", value.get("reliability", _DEFAULT_RELIABILITY_WEIGHT)),
        quote_discipline=cast(
            "Decimal | int", value.get("quote_discipline", _DEFAULT_QUOTE_DISCIPLINE_WEIGHT)
        ),
    )


def score(
    inputs: ScoreInputs, weights: Weights | Mapping[str, object] | None = None
) -> ScoreResult:
    """Compute a tenant-weighted supplier score without model involvement."""

    if not isinstance(inputs, ScoreInputs):
        raise TypeError("inputs must be ScoreInputs")
    resolved_weights = weights_from(Weights() if weights is None else weights)
    values: dict[str, Decimal | None] = {
        "price": None if inputs.price_ratio is None else _price_score(inputs.price_ratio),
        "accuracy": None if inputs.mismatch_rate is None else _accuracy_score(inputs.mismatch_rate),
        "responsiveness": None
        if inputs.response_days is None
        else _responsiveness_score(inputs.response_days),
        "compliance": None
        if inputs.open_contract_breaches is None
        else _compliance_score(inputs.open_contract_breaches),
        "reliability": None
        if inputs.not_honoured_rate is None
        else _rate_score(inputs.not_honoured_rate),
        "quote_discipline": None
        if inputs.expired_quote_rate is None
        else _rate_score(inputs.expired_quote_rate),
    }
    component_weights = {
        "price": resolved_weights.price,
        "accuracy": resolved_weights.accuracy,
        "responsiveness": resolved_weights.responsiveness,
        "compliance": resolved_weights.compliance,
        "reliability": resolved_weights.reliability,
        "quote_discipline": resolved_weights.quote_discipline,
    }
    reasons = [f"{name}_missing" for name, value in values.items() if value is None]
    available: list[tuple[Decimal, Decimal]] = [
        (value, component_weights[name]) for name, value in values.items() if value is not None
    ]
    if not available:
        return ScoreResult(
            score=None,
            components={name: None for name in values},
            reasons=reasons,
        )

    denominator = sum((weight for _, weight in available), _ZERO)
    if denominator <= _ZERO:
        return ScoreResult(
            score=None,
            components={
                name: None if value is None else _rounded(value) for name, value in values.items()
            },
            reasons=[*reasons, "weights_zero"],
        )
    weighted = sum((value * weight for value, weight in available), _ZERO) / denominator
    return ScoreResult(
        score=_rounded(weighted),
        components={
            name: None if value is None else _rounded(value) for name, value in values.items()
        },
        reasons=reasons,
    )


DEFAULT_WEIGHTS = Weights()


__all__ = ["DEFAULT_WEIGHTS", "ScoreInputs", "ScoreResult", "Weights", "score", "weights_from"]
