"""Canonical item matching, review routing, isolation, and pack suggestions."""

from decimal import Decimal
from math import sqrt
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from app.ai.embeddings import EmbeddingTask
from app.ai.match_item import MatchDecision
from app.db.tenant import with_tenant
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.review import ReviewItem
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.services import item_matching
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


def _vector(first: float, second: float = 0.0) -> list[float]:
    return [first, second, *([0.0] * 1022)]


class _Embedder:
    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self.vectors = vectors
        self.tasks: list[EmbeddingTask] = []

    @property
    def attempts(self) -> int:
        return 0

    async def embed(self, texts: list[str], task: EmbeddingTask) -> list[list[float]]:
        self.tasks.append(task)
        return [self.vectors.get(text, _vector(0.0, 1.0)) for text in texts]


class _Provider:
    def __init__(self, decision: MatchDecision | None = None) -> None:
        self.decision = decision or MatchDecision(candidate_index=None, confidence=0.0)
        self.calls: list[dict[str, object]] = []

    async def complete_structured(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        return SimpleNamespace(value=self.decision)


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"Matching {label} {suffix}", f"matching-{label}-{suffix}")
    db.add(tenant)
    await db.commit()
    return tenant


async def _supplier(db: AsyncSession, tenant: Tenant, label: str = "Apex") -> Supplier:
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id,
            name=f"{label} {uuid4().hex[:6]}",
            normalized_name=label.casefold(),
        )
        db.add(supplier)
        await db.flush()
        return supplier


async def _canonical(db: AsyncSession, tenant: Tenant, name: str) -> CanonicalItem:
    async with with_tenant(db, tenant.id):
        item = CanonicalItem.new(tenant_id=tenant.id, name=name, base_unit="each")
        db.add(item)
        await db.flush()
        return item


async def _catalog(  # noqa: PLR0913 -- helper mirrors the persisted catalog shape
    db: AsyncSession,
    tenant: Tenant,
    supplier: Supplier,
    description: str,
    *,
    sku: str | None = None,
    canonical_item_id: UUID | None = None,
) -> CatalogItem:
    async with with_tenant(db, tenant.id):
        catalog = CatalogItem.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            supplier_sku=sku,
            description=description,
            canonical_item_id=canonical_item_id,
        )
        db.add(catalog)
        await db.flush()
        return catalog


@pytest.mark.asyncio
async def test_exact_sku_history_wins_without_model(db: AsyncSession) -> None:
    tenant = await _tenant(db, "sku")
    supplier = await _supplier(db, tenant)
    canonical = await _canonical(db, tenant, "Nitrile gloves, medium")
    catalog = await _catalog(
        db,
        tenant,
        supplier,
        "Gloves nitrile medium 100pk",
        sku="BX-100",
        canonical_item_id=canonical.id,
    )
    provider = _Provider()

    async with with_tenant(db, tenant.id):
        result = await item_matching.match(db, provider, catalog)  # type: ignore[arg-type]

    assert result.canonical_item_id == canonical.id
    assert result.confidence == 1.0
    assert result.method == "supplier_sku"
    assert provider.calls == []
    assert catalog.match_confidence == Decimal("1.0")
    assert catalog.match_method == "supplier_sku"


@pytest.mark.asyncio
async def test_mid_confidence_creates_review_with_candidates(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "mid")
    supplier = await _supplier(db, tenant)
    canonical = await _canonical(db, tenant, "Nitrile gloves, medium")
    catalog = await _catalog(db, tenant, supplier, "Blue exam gloves medium")
    embedder = _Embedder(
        {
            catalog.description: _vector(1.0),
            canonical.name: _vector(0.7, sqrt(1 - 0.7**2)),
        }
    )
    monkeypatch.setattr(item_matching, "_embedder", lambda provider: embedder)
    provider = _Provider(MatchDecision(candidate_index=0, confidence=0.75))

    async with with_tenant(db, tenant.id):
        result = await item_matching.match(db, provider, catalog)  # type: ignore[arg-type]
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == catalog.id))

    assert result.canonical_item_id == canonical.id
    assert result.confidence == 0.75
    assert catalog.canonical_item_id is None
    assert catalog.match_confidence == Decimal("0.75")
    assert catalog.match_method == "model"
    assert review is not None
    assert review.payload is not None
    raw_candidates = review.payload["candidates"]
    assert isinstance(raw_candidates, list)
    first_candidate = raw_candidates[0]
    assert isinstance(first_candidate, dict)
    assert first_candidate["canonical_item_id"] == str(canonical.id)


@pytest.mark.asyncio
async def test_low_confidence_review_without_candidates(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "low")
    supplier = await _supplier(db, tenant)
    canonical = await _canonical(db, tenant, "Corrugated box 400x300x300 SW")
    catalog = await _catalog(db, tenant, supplier, "Quarterly consulting retainer")
    monkeypatch.setattr(
        item_matching,
        "_embedder",
        lambda provider: _Embedder(
            {catalog.description: _vector(1.0), canonical.name: _vector(0.0, 1.0)}
        ),
    )
    provider = _Provider(MatchDecision(candidate_index=None, confidence=0.2))

    async with with_tenant(db, tenant.id):
        result = await item_matching.match(db, provider, catalog)  # type: ignore[arg-type]
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == catalog.id))

    assert result.canonical_item_id is None
    assert result.confidence < 0.6
    assert catalog.match_confidence == Decimal("0.2")
    assert catalog.match_method == "model"
    assert review is not None
    assert review.payload is None


@pytest.mark.asyncio
async def test_model_answer_outside_candidates_rejected(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "outside")
    supplier = await _supplier(db, tenant)
    canonical = await _canonical(db, tenant, "Nitrile gloves, medium")
    catalog = await _catalog(db, tenant, supplier, "Exam glove product")
    monkeypatch.setattr(
        item_matching,
        "_embedder",
        lambda provider: _Embedder(
            {catalog.description: _vector(1.0), canonical.name: _vector(0.7, sqrt(0.51))}
        ),
    )
    provider = _Provider(MatchDecision(candidate_index=99, confidence=0.99))

    async with with_tenant(db, tenant.id):
        result = await item_matching.match(db, provider, catalog)  # type: ignore[arg-type]

    assert result.canonical_item_id is None
    assert result.confidence == 0.0
    assert catalog.canonical_item_id is None


@pytest.mark.asyncio
async def test_never_creates_canonical_item(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_a = await _tenant(db, "no-create-a")
    tenant_b = await _tenant(db, "no-create-b")
    supplier_a = await _supplier(db, tenant_a)
    hidden = await _canonical(db, tenant_b, "Nitrile gloves, medium")
    catalog = await _catalog(db, tenant_a, supplier_a, "Nitrile gloves medium")
    monkeypatch.setattr(
        item_matching,
        "_embedder",
        lambda provider: _Embedder({catalog.description: _vector(1.0), hidden.name: _vector(1.0)}),
    )

    async with with_tenant(db, tenant_a.id):
        count_items = (
            select(func.count())
            .select_from(CanonicalItem)
            .where(CanonicalItem.tenant_id == tenant_a.id)
        )
        before = await db.scalar(count_items)
        result = await item_matching.match(db, _Provider(), catalog)  # type: ignore[arg-type]
        after = await db.scalar(count_items)

    assert before == after == 0
    assert result.canonical_item_id is None
    assert catalog.canonical_item_id is None


@pytest.mark.asyncio
async def test_pack_hint_creates_unconfirmed_pack_suggestion(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "pack")
    supplier = await _supplier(db, tenant)
    canonical = await _canonical(db, tenant, "Nitrile gloves, medium")
    catalog = await _catalog(db, tenant, supplier, "Gloves nitrile medium box of 100")
    monkeypatch.setattr(
        item_matching,
        "_embedder",
        lambda provider: _Embedder(
            {catalog.description: _vector(1.0), canonical.name: _vector(1.0)}
        ),
    )

    async with with_tenant(db, tenant.id):
        result = await item_matching.match(db, _Provider(), catalog)  # type: ignore[arg-type]
        pack = await db.scalar(select(ItemPack).where(ItemPack.canonical_item_id == canonical.id))

    assert result.canonical_item_id == canonical.id
    assert result.confidence >= 0.92
    assert catalog.canonical_item_id == canonical.id
    assert pack is not None
    assert pack.pack_name == "box"
    assert pack.units_per_pack == Decimal("100")
    assert pack.confirmed is False
    assert catalog.item_pack_id == pack.id


@pytest.mark.asyncio
async def test_seed_glove_descriptions_link_to_same_item(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "seed-gloves")
    supplier = await _supplier(db, tenant)
    canonical = await _canonical(db, tenant, "ITM-1001 Nitrile gloves medium")
    historical = await _catalog(
        db,
        tenant,
        supplier,
        "Gloves nitrile medium 100pk",
        canonical_item_id=canonical.id,
    )
    first = await _catalog(db, tenant, supplier, "gloves, NITRILE medium 100pk")
    second = await _catalog(db, tenant, supplier, "BX-100 Nitrile Gloves M")
    monkeypatch.setattr(
        item_matching,
        "_embedder",
        lambda provider: _Embedder(
            {
                second.description: _vector(1.0),
                canonical.name: _vector(1.0),
                historical.description: _vector(1.0),
            }
        ),
    )

    async with with_tenant(db, tenant.id):
        first_result = await item_matching.match(db, _Provider(), first)  # type: ignore[arg-type]
        second_result = await item_matching.match(db, _Provider(), second)  # type: ignore[arg-type]

    assert first_result.canonical_item_id == canonical.id
    assert first_result.confidence >= 0.92
    assert second_result.canonical_item_id == canonical.id
    assert second_result.confidence >= 0.92
    assert first.canonical_item_id == second.canonical_item_id == canonical.id


COVERS: list[str] = []

__all__: list[str] = []
