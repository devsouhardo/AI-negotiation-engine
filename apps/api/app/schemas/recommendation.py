"""Typed response schema for an item's supplier recommendation (#267)."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.base import DisplayPrice
from app.schemas.compare import CompareSupplier

RecommendationStatusOut = Literal["recommended", "insufficient_data", "blocked"]
ReasonCodeOut = Literal[
    "lowest_landed",
    "score_tiebreak",
    "excluded_unverified",
    "excluded_score",
    "blocked_exclusivity",
    "warning_min_volume",
]


class RecommendationEvidence(BaseModel):
    """The source row a candidate price or a constraint reason was read from."""

    source_type: Literal["price_observation", "quote_line", "contract_constraint"]
    source_id: UUID


class RecommendationReason(BaseModel):
    """One stable reason code with deterministic human text."""

    code: ReasonCodeOut
    supplier: CompareSupplier
    text: str
    clause_text: str | None
    clause_ref: str | None
    evidence: RecommendationEvidence | None


class RecommendationCandidate(BaseModel):
    """One supplier considered for the item, with its price, score and source."""

    supplier: CompareSupplier
    incumbent: bool
    landed_unit_price: DisplayPrice | None
    confidence: str | None
    score: Decimal | None
    score_components: dict[str, int | None]
    evidence: RecommendationEvidence | None


class ItemRecommendation(BaseModel):
    """The latest recommendation for one canonical item."""

    canonical_item_id: UUID
    status: RecommendationStatusOut
    supplier: CompareSupplier | None
    landed_unit_price: DisplayPrice | None
    currency: str
    reasons: list[RecommendationReason]
    alternatives: list[RecommendationCandidate]
    blocked_by_constraints: list[RecommendationReason]
    candidates: list[RecommendationCandidate]
    min_supplier_score: Decimal
    computed_at: datetime
    inputs_hash: str


__all__ = [
    "ItemRecommendation",
    "ReasonCodeOut",
    "RecommendationCandidate",
    "RecommendationEvidence",
    "RecommendationReason",
    "RecommendationStatusOut",
]
