"""Tenant-scoped canonical item, pack, and catalog-item endpoints."""

from datetime import UTC, date, datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import ColumnElement, Select, func, select, true, union
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.principal import Principal, current_principal
from app.db.like import LIKE_ESCAPE, contains_pattern
from app.db.tenant import tenant_session
from app.errors import Conflict, NotFound, ValidationFailed
from app.logging import get_logger
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.price_observation import PriceObservation
from app.models.review import ReviewItem, ReviewKind, ReviewStatus
from app.models.supplier import Supplier
from app.models.tenant import AppUser
from app.rules.baseline import NoBaseline
from app.schemas.base import QueryDatetime
from app.schemas.item import (
    CandidateReject,
    CanonicalItemCreate,
    CanonicalItemListOut,
    CanonicalItemOut,
    CanonicalItemPage,
    CanonicalItemUpdate,
    CatalogItemCreate,
    CatalogItemMap,
    CatalogItemOut,
    CatalogItemPatch,
    ItemBaselineOut,
    ItemPackCreate,
    ItemPackOut,
    MatchCandidate,
    PackConfirm,
    UnmappedCatalogItemOut,
)
from app.schemas.price_history import PriceHistory
from app.schemas.recommendation import ItemRecommendation
from app.services import baseline as baseline_service
from app.services.audit import audit, snapshot
from app.services.items import confirm_pack
from app.services.price_history import PriceHistoryFilters, history
from app.services.recommendation import refresh as refresh_recommendation

router = APIRouter(tags=["items"])


def _item_conflict(existing: CanonicalItem) -> Conflict:
    return Conflict(
        f"Canonical item already exists with id {existing.id}",
        type="canonical_item_exists",
        title="Canonical item already exists",
    )


def _pack_conflict(existing: ItemPack) -> Conflict:
    return Conflict(
        f"Item pack already exists with id {existing.id}",
        type="pack_exists",
        title="Pack already exists",
    )


def _catalog_conflict(existing: CatalogItem) -> Conflict:
    return Conflict(
        f"Catalog item already exists with id {existing.id}",
        type="catalog_item_exists",
        title="Catalog item already exists",
    )


async def _item_or_404(session: AsyncSession, item_id: UUID) -> CanonicalItem:
    item = await session.scalar(
        select(CanonicalItem)
        .options(selectinload(CanonicalItem.packs))
        .where(CanonicalItem.id == item_id)
    )
    if item is None:
        raise NotFound(f"Canonical item {item_id} was not found")
    return item


async def _insert_item(session: AsyncSession, item: CanonicalItem) -> None:
    existing = await session.scalar(select(CanonicalItem).where(CanonicalItem.name == item.name))
    if existing is not None:
        raise _item_conflict(existing)
    try:
        async with session.begin_nested():
            session.add(item)
            await session.flush()
    except IntegrityError as exc:
        existing = await session.scalar(
            select(CanonicalItem).where(CanonicalItem.name == item.name)
        )
        if existing is not None:
            raise _item_conflict(existing) from exc
        raise


async def _insert_pack(session: AsyncSession, pack: ItemPack) -> None:
    existing = await session.scalar(
        select(ItemPack).where(
            ItemPack.canonical_item_id == pack.canonical_item_id,
            ItemPack.pack_name == pack.pack_name,
        )
    )
    if existing is not None:
        raise _pack_conflict(existing)
    try:
        async with session.begin_nested():
            session.add(pack)
            await session.flush()
    except IntegrityError as exc:
        existing = await session.scalar(
            select(ItemPack).where(
                ItemPack.canonical_item_id == pack.canonical_item_id,
                ItemPack.pack_name == pack.pack_name,
            )
        )
        if existing is not None:
            raise _pack_conflict(existing) from exc
        raise


async def _insert_catalog_item(session: AsyncSession, item: CatalogItem) -> None:
    if item.supplier_sku is not None:
        existing = await session.scalar(
            select(CatalogItem).where(
                CatalogItem.supplier_id == item.supplier_id,
                CatalogItem.supplier_sku == item.supplier_sku,
            )
        )
        if existing is not None:
            raise _catalog_conflict(existing)
    try:
        async with session.begin_nested():
            session.add(item)
            await session.flush()
    except IntegrityError as exc:
        if item.supplier_sku is not None:
            existing = await session.scalar(
                select(CatalogItem).where(
                    CatalogItem.supplier_id == item.supplier_id,
                    CatalogItem.supplier_sku == item.supplier_sku,
                )
            )
            if existing is not None:
                raise _catalog_conflict(existing) from exc
        raise


async def _validate_pack_item(
    session: AsyncSession,
    canonical_item_id: UUID | None,
    item_pack_id: UUID | None,
) -> None:
    if item_pack_id is None:
        return
    if canonical_item_id is None:
        raise ValidationFailed(
            "item_pack_id requires a matching canonical_item_id",
            type="pack_item_mismatch",
            title="Pack does not belong to item",
        )
    pack = await session.scalar(select(ItemPack).where(ItemPack.id == item_pack_id))
    if pack is None or pack.canonical_item_id != canonical_item_id:
        raise ValidationFailed(
            "item_pack_id does not belong to canonical_item_id",
            type="pack_item_mismatch",
            title="Pack does not belong to item",
        )


@router.post("/items", response_model=CanonicalItemOut, status_code=201)
async def create_item(
    payload: CanonicalItemCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> CanonicalItem:
    """Create a canonical item and record the mutation."""

    item = CanonicalItem.new(
        tenant_id=principal.tenant_id,
        name=payload.name,
        base_unit=payload.base_unit,
        category=payload.category,
    )
    await _insert_item(session, item)
    await session.refresh(item)
    await audit(
        session,
        action="canonical_item.create",
        entity_type="canonical_item",
        entity_id=item.id,
        after=cast("dict[str, object]", snapshot(item)),
        actor=principal,
    )
    await session.flush()
    return item


def _item_filter(q: str, category: str | None) -> ColumnElement[bool]:
    filters: list[ColumnElement[bool]] = []
    pattern = contains_pattern(q)
    if pattern is not None:
        filters.append(CanonicalItem.name.ilike(pattern, escape=LIKE_ESCAPE))
    if category is not None:
        filters.append(CanonicalItem.category == category)
    if not filters:
        return true()
    return filters[0] if len(filters) == 1 else filters[0] & filters[1]


async def _supplier_counts(session: AsyncSession, item_ids: list[UUID]) -> dict[UUID, int]:
    """Distinct suppliers per item, across catalog lines and price observations."""

    if not item_ids:
        return {}
    pairs = union(
        select(CatalogItem.canonical_item_id.label("item_id"), CatalogItem.supplier_id).where(
            CatalogItem.canonical_item_id.in_(item_ids)
        ),
        select(
            PriceObservation.canonical_item_id.label("item_id"), PriceObservation.supplier_id
        ).where(PriceObservation.canonical_item_id.in_(item_ids)),
    ).subquery()
    rows = (
        await session.execute(
            select(pairs.c.item_id, func.count(pairs.c.supplier_id)).group_by(pairs.c.item_id)
        )
    ).all()
    return {item_id: int(count) for item_id, count in rows}


async def _listed_item(
    session: AsyncSession, item: CanonicalItem, supplier_count: int, today: date
) -> CanonicalItemListOut:
    """Attach the item's selected baseline (or why there is none) and supplier count."""

    out = CanonicalItemListOut.model_validate(item)
    out.supplier_count = supplier_count
    result = await baseline_service.for_item(session, item.id, None, today)
    if isinstance(result, NoBaseline):
        out.baseline_reason = result.reason
        return out
    row = (
        await session.execute(
            select(PriceObservation.supplier_id, Supplier.name, Invoice.invoice_number)
            .join(Supplier, Supplier.id == PriceObservation.supplier_id)
            .outerjoin(InvoiceLine, InvoiceLine.id == PriceObservation.source_id)
            .outerjoin(Invoice, Invoice.id == InvoiceLine.invoice_id)
            .where(PriceObservation.id == result.observation_id)
        )
    ).first()
    if row is None:
        out.baseline_reason = "baseline observation not found"
        return out
    supplier_id, supplier_name, invoice_number = row
    out.baseline = ItemBaselineOut(
        price=result.price,
        currency=result.currency,
        source=result.source,
        source_reference=invoice_number or result.source,
        observed_at=result.observed_at,
        supplier_id=supplier_id,
        supplier_name=supplier_name,
    )
    return out


@router.get("/items", response_model=CanonicalItemPage)
async def list_items(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    q: str = Query(default="", pattern=r"^[^\x00]*$"),
    category: str | None = Query(default=None, pattern=r"^[^\x00]*$"),
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
) -> CanonicalItemPage:
    """List canonical items with their packs embedded."""

    search_filter = _item_filter(q, category)
    total = int(
        await session.scalar(select(func.count(CanonicalItem.id)).where(search_filter)) or 0
    )
    items = list(
        (
            await session.scalars(
                select(CanonicalItem)
                .options(selectinload(CanonicalItem.packs))
                .where(search_filter)
                .order_by(CanonicalItem.name, CanonicalItem.id)
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    supplier_counts = await _supplier_counts(session, [item.id for item in items])
    today = datetime.now(UTC).date()
    listed = [
        await _listed_item(session, item, supplier_counts.get(item.id, 0), today) for item in items
    ]
    return CanonicalItemPage(
        items=listed,
        total=total,
        limit=limit,
        offset=offset,
    )


async def _user_names(session: AsyncSession, user_ids: set[UUID]) -> dict[UUID, str]:
    """A display name per app_user id: name, then email (as approvals show people)."""

    if not user_ids:
        return {}
    rows = (
        await session.execute(
            select(AppUser.id, AppUser.name, AppUser.email).where(AppUser.id.in_(user_ids))
        )
    ).all()
    return {user_id: name or str(email) for user_id, name, email in rows}


@router.get("/items/{item_id}", response_model=CanonicalItemListOut)
async def get_item(
    item_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> CanonicalItemListOut:
    """Return one canonical item with its packs, baseline and supplier count, as listed.

    Each confirmed pack also carries who confirmed it, by name.
    """

    item = await _item_or_404(session, item_id)
    counts = await _supplier_counts(session, [item.id])
    out = await _listed_item(session, item, counts.get(item.id, 0), datetime.now(UTC).date())
    names = await _user_names(
        session, {pack.confirmed_by for pack in out.packs if pack.confirmed_by is not None}
    )
    for pack in out.packs:
        if pack.confirmed_by is not None:
            pack.confirmed_by_name = names.get(pack.confirmed_by)
    return out


@router.put("/items/{item_id}", response_model=CanonicalItemOut)
async def update_item(
    item_id: UUID,
    payload: CanonicalItemUpdate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> CanonicalItem:
    """Update a canonical item's mutable fields and refresh a changed name vector."""

    item = await _item_or_404(session, item_id)
    name_changed = payload.name is not None and payload.name != item.name
    if name_changed:
        existing = await session.scalar(
            select(CanonicalItem).where(
                CanonicalItem.name == payload.name, CanonicalItem.id != item.id
            )
        )
        if existing is not None:
            raise _item_conflict(existing)
    before = snapshot(item)
    item.declared_annual_volume = payload.declared_annual_volume
    if payload.name is not None:
        item.name = payload.name
    if name_changed:
        from app.ai.errors import ProviderError  # noqa: PLC0415
        from app.ai.provider import Provider  # noqa: PLC0415
        from app.services.item_matching import refresh_embedding  # noqa: PLC0415

        try:
            await refresh_embedding(session, Provider(session=session, call_kind="request"), item)
        except ProviderError:
            # The rename still stands: the next match run embeds every canonical name
            # again, and until then no vector match uses the old name's vector.
            get_logger().warning("canonical item embedding refresh failed", item_id=str(item.id))
            item.embedding = None
    await session.flush()
    await session.refresh(item)
    await audit(
        session,
        action="canonical_item.update",
        entity_type="canonical_item",
        entity_id=item.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(item)),
        actor=principal,
    )
    await session.flush()
    return item


@router.get("/items/{item_id}/price-history", response_model=PriceHistory)
async def get_price_history(  # noqa: PLR0913, PLR0917 -- filters are the public query contract
    item_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    supplier_id: Annotated[UUID | None, Query()] = None,
    site_id: Annotated[UUID | None, Query()] = None,
    from_: Annotated[QueryDatetime | None, Query(alias="from")] = None,
    to: Annotated[QueryDatetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
) -> PriceHistory:
    """Return a canonical item's observations and normalized monthly series."""

    return await history(
        session,
        item_id,
        PriceHistoryFilters(
            supplier_id=supplier_id,
            site_id=site_id,
            from_=from_,
            to=to,
            limit=limit,
            offset=offset,
            tenant_id=principal.tenant_id,
        ),
    )


@router.get("/items/{item_id}/recommendation", response_model=ItemRecommendation)
async def get_recommendation(
    item_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ItemRecommendation:
    """Return which supplier to buy the item from, with stable reason codes.

    The stored row is reused while its inputs are unchanged, so the answer
    matches what the opportunity scan last recorded unless a price, score,
    constraint or policy moved since.
    """

    return await refresh_recommendation(session, item_id)


@router.post("/items/{item_id}/packs", response_model=ItemPackOut, status_code=201)
async def create_pack(
    item_id: UUID,
    payload: ItemPackCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ItemPack:
    """Create an unconfirmed pack for a canonical item."""

    item = await _item_or_404(session, item_id)
    pack = ItemPack.new(
        tenant_id=principal.tenant_id,
        canonical_item_id=item.id,
        pack_name=payload.pack_name,
        units_per_pack=payload.units_per_pack,
    )
    await _insert_pack(session, pack)
    await session.refresh(pack)
    await audit(
        session,
        action="item_pack.create",
        entity_type="item_pack",
        entity_id=pack.id,
        after=cast("dict[str, object]", snapshot(pack)),
        actor=principal,
    )
    await session.flush()
    return pack


@router.post("/packs/{pack_id}/confirm", response_model=ItemPackOut)
async def confirm_item_pack(
    pack_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    payload: PackConfirm | None = None,
) -> ItemPack:
    """Confirm an unresolved pack through the shared service operation."""

    pack = await confirm_pack(
        session,
        principal,
        pack_id,
        None if payload is None else payload.units_per_pack,
    )
    # Enqueue only the deterministic rerun; normalization itself remains a job
    # concern and never runs in the request handler.
    from app.services.normalization import enqueue_renormalize  # noqa: PLC0415

    await enqueue_renormalize(session, canonical_item_id=pack.canonical_item_id)
    return pack


@router.post("/catalog-items", response_model=CatalogItemOut, status_code=201)
async def create_catalog_item(
    payload: CatalogItemCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> CatalogItem:
    """Create a supplier catalog row without inferring a canonical match."""

    supplier = await session.scalar(select(Supplier).where(Supplier.id == payload.supplier_id))
    if supplier is None:
        raise NotFound(f"Supplier {payload.supplier_id} was not found")
    if payload.canonical_item_id is not None:
        await _item_or_404(session, payload.canonical_item_id)
    await _validate_pack_item(session, payload.canonical_item_id, payload.item_pack_id)
    item = CatalogItem.new(
        tenant_id=principal.tenant_id,
        supplier_id=supplier.id,
        supplier_sku=payload.supplier_sku,
        description=payload.description,
        canonical_item_id=payload.canonical_item_id,
        item_pack_id=payload.item_pack_id,
    )
    await _insert_catalog_item(session, item)
    await session.refresh(item)
    await audit(
        session,
        action="catalog_item.create",
        entity_type="catalog_item",
        entity_id=item.id,
        after=cast("dict[str, object]", snapshot(item)),
        actor=principal,
    )
    await session.flush()
    if item.canonical_item_id is not None:
        from app.services.normalization import enqueue_renormalize  # noqa: PLC0415

        await enqueue_renormalize(session, canonical_item_id=item.canonical_item_id)
    return item


@router.get("/catalog-items", response_model=list[CatalogItemOut])
async def list_catalog_items(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    supplier_id: Annotated[UUID | None, Query()] = None,
    canonical_item_id: Annotated[UUID | None, Query()] = None,
) -> list[CatalogItem]:
    """List supplier catalog rows using optional supplier and item filters."""

    filters: list[ColumnElement[bool]] = []
    if supplier_id is not None:
        filters.append(CatalogItem.supplier_id == supplier_id)
    if canonical_item_id is not None:
        filters.append(CatalogItem.canonical_item_id == canonical_item_id)
    statement = select(CatalogItem).order_by(CatalogItem.description, CatalogItem.id)
    if filters:
        statement = statement.where(*filters)
    return list((await session.scalars(statement)).all())


def _candidates(payload: dict[str, object] | None) -> list[MatchCandidate]:
    raw = (payload or {}).get("candidates")
    if not isinstance(raw, list):
        return []
    return [MatchCandidate.model_validate(candidate) for candidate in raw]


def _unmapped_out(
    item: CatalogItem, supplier_name: str, review: ReviewItem | None
) -> UnmappedCatalogItemOut:
    return UnmappedCatalogItemOut(
        id=item.id,
        supplier_id=item.supplier_id,
        supplier_name=supplier_name,
        supplier_sku=item.supplier_sku,
        description=item.description,
        review_item_id=review.id if review is not None else None,
        candidates=_candidates(review.payload if review is not None else None),
    )


def _open_match_reviews() -> Select[tuple[ReviewItem]]:
    return select(ReviewItem).where(
        ReviewItem.kind == ReviewKind.ITEM_MATCH.value,
        ReviewItem.subject_type == "catalog_item",
        ReviewItem.status == ReviewStatus.OPEN.value,
    )


@router.get("/catalog-items/unmapped", response_model=list[UnmappedCatalogItemOut])
async def list_unmapped_catalog_items(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    candidate_item_id: Annotated[UUID | None, Query()] = None,
) -> list[UnmappedCatalogItemOut]:
    """Catalog items with no canonical item, each with its open match review (#672).

    ``candidate_item_id`` keeps only the lines whose open match question proposes
    that canonical item: the "Is this the same item?" suggestions on Items (#792).
    """

    rows = (
        await session.execute(
            select(CatalogItem, Supplier.name)
            .join(Supplier, Supplier.id == CatalogItem.supplier_id)
            .where(CatalogItem.canonical_item_id.is_(None))
            .order_by(CatalogItem.description, CatalogItem.id)
        )
    ).all()
    reviews = {
        review.subject_id: review for review in (await session.scalars(_open_match_reviews())).all()
    }
    result = [
        _unmapped_out(item, supplier_name, reviews.get(item.id)) for item, supplier_name in rows
    ]
    if candidate_item_id is None:
        return result
    return [
        row
        for row in result
        if any(candidate.canonical_item_id == candidate_item_id for candidate in row.candidates)
    ]


@router.post(
    "/catalog-items/{catalog_item_id}/reject-candidate", response_model=UnmappedCatalogItemOut
)
async def reject_candidate(
    catalog_item_id: UUID,
    payload: CandidateReject,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> UnmappedCatalogItemOut:
    """Not this: drop one proposed item from a supplier line's open match question (#792).

    The question stays open with its other candidates, so Check can still match
    the line; nothing is linked. Saying it again changes nothing.
    """

    row = (
        await session.execute(
            select(CatalogItem, Supplier.name)
            .join(Supplier, Supplier.id == CatalogItem.supplier_id)
            .where(CatalogItem.id == catalog_item_id)
        )
    ).first()
    if row is None:
        raise NotFound(f"Catalog item {catalog_item_id} was not found")
    item, supplier_name = row
    review = await session.scalar(_open_match_reviews().where(ReviewItem.subject_id == item.id))
    if review is None:
        raise Conflict(
            f"Catalog item {catalog_item_id} has no open match question",
            type="review_not_open",
            title="No open match question for this line",
        )
    raw = (review.payload or {}).get("candidates")
    candidates = raw if isinstance(raw, list) else []
    kept = [
        candidate
        for candidate in candidates
        if not (
            isinstance(candidate, dict)
            and candidate.get("canonical_item_id") == str(payload.canonical_item_id)
        )
    ]
    if len(kept) != len(candidates):
        # ponytail: the next match run (after an import) rewrites the candidates and may
        # propose this item again; keep rejected ids in the payload if that bites.
        before = snapshot(review)
        review.payload = {**(review.payload or {}), "candidates": kept}
        await session.flush()
        await audit(
            session,
            action="review.candidate_rejected",
            entity_type="review_item",
            entity_id=review.id,
            before=cast("dict[str, object]", before),
            after=cast("dict[str, object]", snapshot(review)),
            actor=principal,
        )
        await session.flush()
    return _unmapped_out(item, supplier_name, review)


@router.post("/catalog-items/{catalog_item_id}/map", response_model=CatalogItemOut)
async def map_catalog_item_route(
    catalog_item_id: UUID,
    payload: CatalogItemMap,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> CatalogItem:
    """Link a catalog item to a picked or newly created canonical item and its pack (#672, #759)."""

    from app.services.item_mapping import map_catalog_item  # noqa: PLC0415

    item = await session.scalar(select(CatalogItem).where(CatalogItem.id == catalog_item_id))
    if item is None:
        raise NotFound(f"Catalog item {catalog_item_id} was not found")
    await map_catalog_item(
        session,
        item,
        canonical_item_id=payload.canonical_item_id,
        create_item=payload.create_item,
        actor=principal,
        item_pack_id=payload.item_pack_id,
        new_pack=payload.new_pack,
    )
    await session.flush()
    await session.refresh(item)
    return item


@router.patch("/catalog-items/{catalog_item_id}", response_model=CatalogItemOut)
async def patch_catalog_item(
    catalog_item_id: UUID,
    payload: CatalogItemPatch,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> CatalogItem:
    """Update only the canonical mapping of a catalog row."""

    item = await session.scalar(select(CatalogItem).where(CatalogItem.id == catalog_item_id))
    if item is None:
        raise NotFound(f"Catalog item {catalog_item_id} was not found")
    canonical_item_id = (
        payload.canonical_item_id
        if "canonical_item_id" in payload.model_fields_set
        else item.canonical_item_id
    )
    item_pack_id = (
        payload.item_pack_id if "item_pack_id" in payload.model_fields_set else item.item_pack_id
    )
    if canonical_item_id is not None:
        await _item_or_404(session, canonical_item_id)
    await _validate_pack_item(session, canonical_item_id, item_pack_id)
    previous_canonical_item_id = item.canonical_item_id
    previous_item_pack_id = item.item_pack_id
    before = snapshot(item)
    item.canonical_item_id = canonical_item_id
    item.item_pack_id = item_pack_id
    await session.flush()
    await session.refresh(item)
    await audit(
        session,
        action="catalog_item.update",
        entity_type="catalog_item",
        entity_id=item.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(item)),
        actor=principal,
    )
    await session.flush()
    if previous_canonical_item_id != canonical_item_id or previous_item_pack_id != item_pack_id:
        from app.services.item_matching import backfill_observations  # noqa: PLC0415
        from app.services.normalization import enqueue_renormalize  # noqa: PLC0415

        # Existing price rows follow the new mapping, or renormalize finds none.
        await backfill_observations(session, item, principal)

        affected_items = {
            value for value in (previous_canonical_item_id, canonical_item_id) if value is not None
        }
        for affected_item_id in affected_items:
            await enqueue_renormalize(session, canonical_item_id=affected_item_id)
    return item


__all__ = ["router"]
