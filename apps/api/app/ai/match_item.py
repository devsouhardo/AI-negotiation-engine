"""Bounded model tiebreak for canonical item candidates."""

import json
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.ai.prompts import load as load_prompt
from app.ai.provider import Provider, UntrustedText


class MatchDecision(BaseModel):
    """One zero-based candidate choice, or no match, with calibrated confidence."""

    model_config = ConfigDict(extra="forbid", strict=True)

    candidate_index: int | None = Field(default=None, ge=0)
    confidence: float = Field(ge=0, le=1)


async def choose_candidate(
    provider: Provider,
    *,
    description: str,
    candidate_names: list[str],
    subject_id: UUID | None = None,
    case: str | None = None,
) -> MatchDecision:
    """Let the model choose only within the supplied ordered candidates."""

    candidates = json.dumps(candidate_names, ensure_ascii=True)
    result = await provider.complete_structured(
        prompt=load_prompt("match_item"),
        schema=MatchDecision,
        user_blocks=[
            UntrustedText(text=f"Candidate names by zero-based index:\n{candidates}"),
            UntrustedText(text=f"Catalog description:\n{description}"),
        ],
        subject=None if subject_id is None else ("catalog_item", subject_id),
        tier="fast",
        case=case,
    )
    decision = result.value
    if decision.candidate_index is not None and decision.candidate_index >= len(candidate_names):
        return MatchDecision(candidate_index=None, confidence=0.0)
    return decision


__all__ = ["MatchDecision", "choose_candidate"]
