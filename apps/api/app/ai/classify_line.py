"""Bounded model classification for lines the deterministic rules cannot decide."""

import json
from collections.abc import Mapping, Sequence
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, RootModel

from app.ai.prompts import load as load_prompt
from app.ai.provider import Provider, UntrustedText

MAX_BATCH_SIZE = 40


class LineDecision(BaseModel):
    """One model decision, indexed relative to the submitted batch."""

    model_config = ConfigDict(extra="forbid", strict=True)

    index: int = Field(ge=0)
    line_type: Literal["goods", "freight", "discount", "tax", "other"]
    confidence: float = Field(ge=0, le=1)


class LineClassifications(RootModel[list[LineDecision]]):
    """Structured response whose root is the required list of decisions."""


def _value(line: object, name: str) -> object:
    if isinstance(line, Mapping):
        return line.get(name)
    return getattr(line, name, None)


def _render_lines(lines: Sequence[object]) -> str:
    payload: list[dict[str, object]] = []
    for index, line in enumerate(lines):
        payload.append(
            {
                "index": index,
                "description": str(
                    _value(line, "description") or _value(line, "supplier_description") or ""
                ),
                "amount": str(_value(line, "amount") or _value(line, "quoted_price") or ""),
                "quantity": str(_value(line, "quantity") or ""),
                "hint": str(_value(line, "hint") or _value(line, "line_type") or "goods"),
            }
        )
    return json.dumps(payload, ensure_ascii=True, sort_keys=True)


async def classify(
    provider: Provider,
    lines: Sequence[object],
    *,
    subject_id: object | None = None,
    case: str | None = None,
) -> list[LineDecision]:
    """Classify at most 40 lines in one structured model call."""

    if not lines:
        return []
    if len(lines) > MAX_BATCH_SIZE:
        raise ValueError(f"classify accepts at most {MAX_BATCH_SIZE} lines")
    subject = None
    if subject_id is not None:
        from uuid import UUID  # noqa: PLC0415

        if isinstance(subject_id, UUID):
            subject = ("document", subject_id)
    result = await provider.complete_structured(
        prompt=load_prompt("classify_line"),
        schema=LineClassifications,
        user_blocks=[UntrustedText(text=_render_lines(lines))],
        subject=subject,
        tier="fast",
        case=case,
    )
    value: object = getattr(result, "value", None)
    if value is None:
        raise TypeError("structured classifier result has no value")
    if isinstance(value, LineClassifications):
        return value.root
    return cast("list[LineDecision]", value)


__all__ = [
    "MAX_BATCH_SIZE",
    "LineClassifications",
    "LineDecision",
    "classify",
]
