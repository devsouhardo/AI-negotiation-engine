"""Tenant-scoped canonical item matching with conservative review routing."""

import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from time import monotonic
from typing import cast
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import Embedder, EmbeddingTask, VertexEmbedder
from app.ai.match_item import choose_candidate
from app.ai.provider import Provider
from app.db.guard import current_tenant_id
from app.errors import ValidationFailed
from app.models.invoice import InvoiceLine
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.price_observation import PriceObservation
from app.models.purchase import PurchaseOrderLine
from app.models.quote import QuoteLine
from app.models.review import ReviewItem, ReviewKind, ReviewStatus
from app.services.audit import Actor, audit, snapshot
from app.services.review import route_to_review

MATCH_JOB = "match_catalog_items"
AUTO_LINK_THRESHOLD = 0.92
REVIEW_CANDIDATE_THRESHOLD = 0.60
_EMBEDDING_DIMENSIONS = 1024
_MAX_CANDIDATES = 5
_NORMALIZE = re.compile(r"[^a-z0-9]+")
_PACK_HINT = re.compile(
    r"\b(?P<name>box|case|carton|pack)\s*(?:of|/|x)?\s*(?P<count>[1-9]\d{0,8})\b",
    re.IGNORECASE,
)
_PACK_SUFFIX_HINT = re.compile(r"\b(?P<count>[1-9]\d{0,8})\s*(?:pk|pack)\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class MatchResult:
    """The best bounded match decision and the signal that produced it."""

    canonical_item_id: UUID | None
    confidence: float
    method: str


@dataclass(frozen=True, slots=True)
class _Candidate:
    item: CanonicalItem
    score: float


def _embedder(provider: Provider) -> Embedder:
    return VertexEmbedder(provider=provider)


def _normalized(value: str) -> str:
    return " ".join(_NORMALIZE.sub(" ", value.casefold()).split())


def _tenant_id() -> UUID:
    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("item matching requires tenant context")
    return tenant_id


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != _EMBEDDING_DIMENSIONS or len(right) != _EMBEDDING_DIMENSIONS:
        raise RuntimeError("item embeddings must contain exactly 1024 dimensions")
    denominator = math.sqrt(sum(value * value for value in left)) * math.sqrt(
        sum(value * value for value in right)
    )
    if denominator == 0:
        return 0.0
    return max(0.0, min(1.0, sum(a * b for a, b in zip(left, right, strict=True)) / denominator))


async def _record_embedding(
    embedder: Embedder,
    *,
    texts: list[str],
    duration_ms: int,
    error: Exception | None = None,
) -> None:
    if not isinstance(embedder, VertexEmbedder):
        return
    input_tokens = embedder.input_tokens or sum((len(text) + 3) // 4 for text in texts)
    settings = embedder.settings
    await embedder.provider.record_embedding_usage(
        model=settings.AI_EMBED_MODEL or settings.AI_MODEL,
        subject=None,
        input_tokens=input_tokens,
        duration_ms=duration_ms,
        status="error" if error is not None else "ok",
        error=type(error).__name__ if error is not None else None,
        attempts=embedder.attempts,
    )


async def _embed(
    embedder: Embedder,
    texts: list[str],
    task: EmbeddingTask,
) -> list[list[float]]:
    started = monotonic()
    try:
        vectors = await embedder.embed(texts, task)
    except Exception as error:
        await _record_embedding(
            embedder,
            texts=texts,
            duration_ms=int((monotonic() - started) * 1000),
            error=error,
        )
        raise
    await _record_embedding(
        embedder,
        texts=texts,
        duration_ms=int((monotonic() - started) * 1000),
    )
    if len(vectors) != len(texts):
        raise RuntimeError("embedding response vector count did not match item texts")
    return vectors


async def refresh_embedding(
    session: AsyncSession,
    provider: Provider,
    canonical_item: CanonicalItem,
) -> None:
    """Refresh one canonical name embedding after a name mutation."""

    vectors = await _embed(_embedder(provider), [canonical_item.name], "RETRIEVAL_DOCUMENT")
    if len(vectors[0]) != _EMBEDDING_DIMENSIONS:
        raise RuntimeError("canonical item embedding must contain exactly 1024 dimensions")
    canonical_item.embedding = vectors[0]
    await session.flush()


async def _exact_history(
    session: AsyncSession,
    catalog_item: CatalogItem,
) -> MatchResult | None:
    tenant_id = _tenant_id()
    if catalog_item.supplier_sku is not None:
        sku_match = await session.scalar(
            select(CatalogItem)
            .where(
                CatalogItem.supplier_id == catalog_item.supplier_id,
                CatalogItem.tenant_id == tenant_id,
                CatalogItem.supplier_sku == catalog_item.supplier_sku,
                CatalogItem.canonical_item_id.is_not(None),
            )
            .order_by(CatalogItem.id)
            .limit(1)
        )
        if sku_match is not None:
            return MatchResult(sku_match.canonical_item_id, 1.0, "supplier_sku")

    normalized = _normalized(catalog_item.description)
    rows = list(
        (
            await session.scalars(
                select(CatalogItem)
                .where(
                    CatalogItem.supplier_id == catalog_item.supplier_id,
                    CatalogItem.tenant_id == tenant_id,
                    CatalogItem.canonical_item_id.is_not(None),
                )
                .order_by(CatalogItem.id)
            )
        ).all()
    )
    matches = {
        row.canonical_item_id
        for row in rows
        if _normalized(row.description) == normalized and row.canonical_item_id is not None
    }
    if len(matches) == 1:
        return MatchResult(next(iter(matches)), 1.0, "normalized_description")
    return None


async def _embedding_candidates(
    session: AsyncSession,
    provider: Provider,
    catalog_item: CatalogItem,
) -> list[_Candidate]:
    tenant_id = _tenant_id()
    items = list(
        (
            await session.scalars(
                select(CanonicalItem)
                .where(CanonicalItem.tenant_id == tenant_id)
                .order_by(CanonicalItem.id)
            )
        ).all()
    )
    if not items:
        return []

    linked_rows = (
        await session.execute(
            select(CatalogItem.canonical_item_id, CatalogItem.description)
            .where(
                CatalogItem.tenant_id == tenant_id,
                CatalogItem.canonical_item_id.is_not(None),
            )
            .order_by(CatalogItem.id)
        )
    ).all()
    descriptions: dict[UUID, list[str]] = {item.id: [] for item in items}
    for canonical_item_id, description in linked_rows:
        if canonical_item_id in descriptions:
            descriptions[canonical_item_id].append(description)

    texts: list[str] = []
    owners: list[UUID] = []
    name_positions: dict[UUID, int] = {}
    for item in items:
        name_positions[item.id] = len(texts)
        texts.append(item.name)
        owners.append(item.id)
        for description in descriptions[item.id]:
            texts.append(description)
            owners.append(item.id)

    embedder = _embedder(provider)
    query_vector = (await _embed(embedder, [catalog_item.description], "RETRIEVAL_QUERY"))[0]
    document_vectors = await _embed(embedder, texts, "RETRIEVAL_DOCUMENT")
    scores = {item.id: 0.0 for item in items}
    for owner, vector in zip(owners, document_vectors, strict=True):
        scores[owner] = max(scores[owner], _cosine(query_vector, vector))
    for item in items:
        item.embedding = document_vectors[name_positions[item.id]]
    await session.flush()

    ranked = [_Candidate(item=item, score=scores[item.id]) for item in items]
    ranked.sort(key=lambda candidate: (-candidate.score, candidate.item.id.hex))
    return ranked[:_MAX_CANDIDATES]


def _candidate_payload(candidates: list[_Candidate]) -> dict[str, object]:
    return {
        "candidates": [
            {
                "canonical_item_id": str(candidate.item.id),
                "name": candidate.item.name,
                "score": round(candidate.score, 6),
            }
            for candidate in candidates
        ]
    }


def _pack_suggestion(description: str) -> tuple[str, Decimal] | None:
    match = _PACK_HINT.search(description)
    if match is not None:
        return match.group("name").casefold(), Decimal(match.group("count"))
    suffix = _PACK_SUFFIX_HINT.search(description)
    if suffix is not None:
        return "pack", Decimal(suffix.group("count"))
    return None


async def _attach_pack_suggestion(
    session: AsyncSession,
    catalog_item: CatalogItem,
    canonical_item: CanonicalItem,
) -> None:
    if catalog_item.item_pack_id is not None:
        current = await session.get(ItemPack, catalog_item.item_pack_id)
        if current is not None and current.canonical_item_id == canonical_item.id:
            return  # a person chose this pack; never replace it with a guess
        catalog_item.item_pack_id = None  # another item's pack never follows a re-map
    suggestion = _pack_suggestion(catalog_item.description)
    if suggestion is None:
        return
    pack_name, units = suggestion
    pack = await session.scalar(
        select(ItemPack).where(
            ItemPack.tenant_id == _tenant_id(),
            ItemPack.canonical_item_id == canonical_item.id,
            ItemPack.pack_name == pack_name,
        )
    )
    if pack is None:
        pack = ItemPack.new(
            tenant_id=catalog_item.tenant_id,
            canonical_item_id=canonical_item.id,
            pack_name=pack_name,
            units_per_pack=units,
        )
        session.add(pack)
        await session.flush()
    catalog_item.item_pack_id = pack.id


async def backfill_observations(
    session: AsyncSession, catalog_item: CatalogItem, actor: Actor | None = None
) -> int:
    """Copy a catalog item's mapping onto every price row sourced from it (#672).

    Price observations carry no catalog id; they point at the PO or invoice
    line they came from, and those lines carry it. Still-unmapped observations
    take the whole mapping; an observation already on this canonical item but
    with no pack takes the item's pack, once, under an audit row (#759). Quote
    lines carry the catalog id directly and follow every mapping. Each changed
    row goes back to ``pending`` so normalization reruns. Returns the number of
    rows changed.
    """

    tenant_id = _tenant_id()
    if catalog_item.canonical_item_id is None:
        return 0
    source_ids = (
        select(PurchaseOrderLine.id)
        .where(
            PurchaseOrderLine.tenant_id == tenant_id,
            PurchaseOrderLine.catalog_item_id == catalog_item.id,
        )
        .union_all(
            select(InvoiceLine.id).where(
                InvoiceLine.tenant_id == tenant_id,
                InvoiceLine.catalog_item_id == catalog_item.id,
            )
        )
    )
    reattached: list[UUID] = []
    if catalog_item.item_pack_id is not None:
        # The trigger lets a mapped row's pack go from NULL to a pack, never change.
        reattached = list(
            (
                await session.scalars(
                    update(PriceObservation)
                    .where(
                        PriceObservation.tenant_id == tenant_id,
                        PriceObservation.canonical_item_id == catalog_item.canonical_item_id,
                        PriceObservation.item_pack_id.is_(None),
                        PriceObservation.source_id.in_(source_ids),
                    )
                    .values(item_pack_id=catalog_item.item_pack_id, normalization_status="pending")
                    .returning(PriceObservation.id)
                    .execution_options(synchronize_session=False)
                )
            ).all()
        )
    if reattached:
        await audit(
            session,
            action="price_observation.pack_attach",
            entity_type="catalog_item",
            entity_id=catalog_item.id,
            after={
                "item_pack_id": str(catalog_item.item_pack_id),
                "price_observation_ids": [str(row_id) for row_id in reattached],
            },
            actor=actor,
        )
    values = {
        "canonical_item_id": catalog_item.canonical_item_id,
        "item_pack_id": catalog_item.item_pack_id,
        "normalization_status": "pending",
    }
    observations = await session.execute(
        update(PriceObservation)
        .where(
            PriceObservation.tenant_id == tenant_id,
            # Observations are append-only; only a never-mapped row takes a
            # mapping (migration 0672). A re-mapped item keeps its history.
            PriceObservation.canonical_item_id.is_(None),
            PriceObservation.source_id.in_(source_ids),
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    quote_lines = await session.execute(
        update(QuoteLine)
        .where(QuoteLine.tenant_id == tenant_id, QuoteLine.catalog_item_id == catalog_item.id)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    return (
        len(reattached)
        + int(getattr(observations, "rowcount", 0) or 0)
        + int(getattr(quote_lines, "rowcount", 0) or 0)
    )


async def enqueue_matching(session: AsyncSession, catalog_item_ids: list[UUID]) -> None:
    """Queue one idempotent matching run for these catalog items."""

    if not catalog_item_ids:
        return
    from app.jobs.queue import enqueue  # noqa: PLC0415

    ids = sorted(str(item_id) for item_id in catalog_item_ids)
    digest = sha256(",".join(ids).encode()).hexdigest()
    await enqueue(
        session,
        MATCH_JOB,
        {"catalog_item_ids": ids},
        f"{MATCH_JOB}:{digest}",
        tenant_id=_tenant_id(),
    )


async def _resolve_open_match_reviews(
    session: AsyncSession,
    catalog_item: CatalogItem,
    actor: Actor | None,
) -> None:
    items = (
        await session.scalars(
            select(ReviewItem).where(
                ReviewItem.tenant_id == _tenant_id(),
                ReviewItem.kind == ReviewKind.ITEM_MATCH.value,
                ReviewItem.subject_type == "catalog_item",
                ReviewItem.subject_id == catalog_item.id,
                ReviewItem.status == ReviewStatus.OPEN.value,
            )
        )
    ).all()
    for item in items:
        before = snapshot(item)
        item.status = ReviewStatus.RESOLVED.value
        item.resolution = {
            "action": "link_item",
            "canonical_item_id": str(catalog_item.canonical_item_id),
        }
        item.resolved_by = getattr(actor, "user_id", None)
        item.resolved_at = datetime.now(UTC)
        await session.flush()
        await audit(
            session,
            action="review.resolved",
            entity_type="review_item",
            entity_id=item.id,
            before=cast("dict[str, object]", before),
            after=cast("dict[str, object]", snapshot(item)),
            actor=actor,
        )


async def link(  # noqa: PLR0913 -- the link plus an optional chosen pack
    session: AsyncSession,
    catalog_item: CatalogItem,
    canonical_item: CanonicalItem,
    method: str,
    actor: Actor | None,
    *,
    item_pack_id: UUID | None = None,
) -> None:
    """Persist a tenant-safe catalog link with a chosen pack or a pack suggestion.

    ``item_pack_id`` is a pack a person chose; without one the description may
    suggest an unconfirmed pack. The link also copies the mapping onto the
    item's existing price rows, resolves any open "map this item" review for it
    and queues normalization.
    """

    if catalog_item.tenant_id != canonical_item.tenant_id:
        raise ValidationFailed(
            "Catalog and canonical items must belong to the same tenant",
            type="cross_tenant_item_link",
            title="Cross-tenant item link rejected",
        )
    before = snapshot(catalog_item)
    catalog_item.canonical_item_id = canonical_item.id
    catalog_item.match_method = method
    if item_pack_id is not None:
        catalog_item.item_pack_id = item_pack_id
    await _attach_pack_suggestion(session, catalog_item, canonical_item)
    await session.flush()
    await audit(
        session,
        action="catalog_item.link",
        entity_type="catalog_item",
        entity_id=catalog_item.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(catalog_item)),
        actor=actor,
    )
    await session.flush()
    await backfill_observations(session, catalog_item, actor)
    await _resolve_open_match_reviews(session, catalog_item, actor)
    await session.flush()
    # Imported lazily: normalization imports the review module this one uses.
    from app.services.normalization import enqueue_renormalize  # noqa: PLC0415

    await enqueue_renormalize(session, canonical_item_id=canonical_item.id)


async def _apply_result(
    session: AsyncSession,
    catalog_item: CatalogItem,
    result: MatchResult,
    candidates: list[_Candidate],
) -> MatchResult:
    catalog_item.match_confidence = Decimal(str(result.confidence))
    catalog_item.match_method = result.method
    if result.canonical_item_id is not None and result.confidence >= AUTO_LINK_THRESHOLD:
        canonical_item = await session.scalar(
            select(CanonicalItem).where(
                CanonicalItem.id == result.canonical_item_id,
                CanonicalItem.tenant_id == _tenant_id(),
            )
        )
        if canonical_item is None:
            return MatchResult(None, 0.0, "none")
        await link(session, catalog_item, canonical_item, result.method, None)
        return result

    payload = (
        _candidate_payload(candidates) if result.confidence >= REVIEW_CANDIDATE_THRESHOLD else None
    )
    await route_to_review(
        session,
        kind=ReviewKind.ITEM_MATCH.value,
        subject_type="catalog_item",
        subject_id=catalog_item.id,
        reason=f"Canonical item match confidence {result.confidence:.4f} is below 0.9200",
        dedupe_key=f"item_match:{catalog_item.id}",
        payload=payload,
    )
    return result


async def match(
    session: AsyncSession,
    provider: Provider,
    catalog_item: CatalogItem,
) -> MatchResult:
    """Match one catalog row using ordered deterministic and bounded AI signals."""

    if catalog_item.tenant_id != _tenant_id():
        raise ValidationFailed(
            "Catalog item must belong to the active tenant",
            type="cross_tenant_item_match",
            title="Cross-tenant item match rejected",
        )

    exact = await _exact_history(session, catalog_item)
    if exact is not None:
        return await _apply_result(session, catalog_item, exact, [])

    candidates = await _embedding_candidates(session, provider, catalog_item)
    if not candidates:
        return await _apply_result(session, catalog_item, MatchResult(None, 0.0, "none"), [])
    if candidates[0].score >= AUTO_LINK_THRESHOLD:
        embedding_result = MatchResult(
            candidates[0].item.id,
            candidates[0].score,
            "embedding",
        )
        return await _apply_result(session, catalog_item, embedding_result, candidates)

    decision = await choose_candidate(
        provider,
        description=catalog_item.description,
        candidate_names=[candidate.item.name for candidate in candidates],
        subject_id=catalog_item.id,
    )
    selected = (
        None if decision.candidate_index is None else candidates[decision.candidate_index].item.id
    )
    result = MatchResult(selected, decision.confidence, "model")
    return await _apply_result(session, catalog_item, result, candidates)


__all__ = [
    "AUTO_LINK_THRESHOLD",
    "MATCH_JOB",
    "MatchResult",
    "backfill_observations",
    "enqueue_matching",
    "link",
    "match",
    "refresh_embedding",
]
