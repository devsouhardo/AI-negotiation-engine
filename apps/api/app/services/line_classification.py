"""Rules-first line classification and review routing."""

from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.classify_line import classify
from app.ai.provider import Provider
from app.models.enums import LineType
from app.models.review import ReviewKind
from app.rules.line_type import classify_by_rules
from app.services.review import route_to_review

_CONFIDENCE_THRESHOLD = 0.8


def _field(line: object, name: str) -> object:
    return getattr(line, name, None)


def _description(line: object) -> str:
    value = _field(line, "description") or _field(line, "supplier_description")
    return str(value or "")


def _decimal(line: object, name: str) -> Decimal | None:
    value = _field(line, name)
    if isinstance(value, Decimal):
        return value
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _amount(line: object) -> Decimal | None:
    return (
        _decimal(line, "amount") or _decimal(line, "quoted_price") or _decimal(line, "unit_price")
    )


def _hint(line: object) -> str:
    return str(_field(line, "hint") or _field(line, "line_type") or LineType.GOODS.value)


def _quantity_acceptable(line: object) -> bool:
    """A quote often prices a pack with no order quantity; only a stated non-positive one fails."""
    quantity = _decimal(line, "quantity")
    if quantity is None:
        quantity = _decimal(line, "min_quantity")
    return quantity is None or quantity > 0


def _set_classification(line: object, line_type: LineType, source: str) -> None:
    line.line_type = line_type.value  # type: ignore[attr-defined]
    current_meta = getattr(line, "meta", None)
    meta = dict(current_meta) if isinstance(current_meta, dict) else {}
    meta["line_type_source"] = source
    line.meta = meta  # type: ignore[attr-defined]


async def classify_lines(
    session: AsyncSession,
    provider: Provider,
    lines: Sequence[object],
    *,
    subject_id: UUID | None = None,
) -> Sequence[object]:
    """Classify lines in place and route low-confidence decisions to review."""

    undecided: list[tuple[int, object]] = []
    low_confidence = False
    for index, line in enumerate(lines):
        amount = _amount(line)
        rule_decision = classify_by_rules(_description(line), amount, _hint(line))
        if rule_decision is not None:
            if rule_decision is LineType.GOODS and (
                amount is None or amount <= 0 or not _quantity_acceptable(line)
            ):
                _set_classification(line, LineType.OTHER, "rule")
                low_confidence = True
            else:
                _set_classification(line, rule_decision, "rule")
            continue
        undecided.append((index, line))

    for offset in range(0, len(undecided), 40):
        batch = undecided[offset : offset + 40]
        decisions = await classify(provider, [line for _, line in batch], subject_id=subject_id)
        by_index = {decision.index: decision for decision in decisions}
        for relative_index, (_index, line) in enumerate(batch):
            model_decision = by_index.get(relative_index)
            if model_decision is None or model_decision.confidence < _CONFIDENCE_THRESHOLD:
                _set_classification(line, LineType.OTHER, "model")
                low_confidence = True
                continue
            line_type = (
                model_decision.line_type
                if isinstance(model_decision.line_type, LineType)
                else LineType(str(model_decision.line_type))
            )
            model_amount = _amount(line)
            if line_type is LineType.GOODS and (
                model_amount is None or model_amount <= 0 or not _quantity_acceptable(line)
            ):
                line_type = LineType.OTHER
                low_confidence = True
            _set_classification(line, line_type, "model")

    if low_confidence:
        review_subject = subject_id
        if review_subject is None:
            candidate = next((getattr(line, "id", None) for line in lines), None)
            review_subject = candidate if isinstance(candidate, UUID) else None
        if review_subject is not None:
            await route_to_review(
                session,
                kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
                subject_type="document" if subject_id is not None else "quote_line",
                subject_id=review_subject,
                reason="line_type",
                dedupe_key=f"line_type:{review_subject}",
            )
    return lines


__all__ = ["classify_lines"]
