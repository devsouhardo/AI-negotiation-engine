"""Batch job that persists deterministic normalization results."""

from collections.abc import Sequence
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.jobs.queue import enqueue, rerun_key
from app.jobs.registry import job
from app.models.enums import LineType
from app.models.invoice import InvoiceLine
from app.models.item import CatalogItem
from app.models.price_observation import PriceObservation, SourceType
from app.models.purchase import PurchaseOrderLine
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewItem, ReviewKind
from app.models.tenant_settings import TenantSettings
from app.rules.types import Unresolved
from app.services.normalization import fx_for_session, normalize_row
from app.services.review import route_to_review

_BATCH_SIZE = 500
_REALIZABLE_SOURCE_TYPES = {SourceType.INVOICE.value, SourceType.PO.value}
_SOURCE_LINES: dict[str, type[PurchaseOrderLine] | type[InvoiceLine]] = {
    SourceType.PO.value: PurchaseOrderLine,
    SourceType.INVOICE.value: InvoiceLine,
}
_REVIEW_KINDS = {
    "pack_unconfirmed": "pack_unresolved",
    "tax_unknown": "tax_unresolved",
}

Row = PriceObservation | QuoteLine


def _uuid_value(value: object, name: str) -> UUID:
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError as exc:
            raise ValueError(f"{name} must be a UUID") from exc
    raise ValueError(f"{name} must be a UUID")


def _uuid_values(value: object) -> list[UUID]:
    if not isinstance(value, list):
        raise ValueError("observation_ids must be a list")
    return [_uuid_value(item, "observation_ids entry") for item in value]


async def _load_rows(session: AsyncSession, payload: dict[str, object]) -> list[Row]:
    """Load one scope in stable order, one row beyond the batch boundary."""

    # Rows without a canonical mapping are intentionally left pending for the
    # matching workflow; normalization needs the item's base unit and pack.
    observation_query = select(PriceObservation).where(
        PriceObservation.canonical_item_id.is_not(None)
    )
    quote_query = select(QuoteLine).where(
        QuoteLine.canonical_item_id.is_not(None),
        QuoteLine.line_type == LineType.GOODS.value,
    )
    all_pending = payload.get("all_pending") is True
    observation_ids: list[UUID] | None = None
    if "observation_ids" in payload:
        observation_ids = _uuid_values(payload["observation_ids"])
        observation_query = observation_query.where(PriceObservation.id.in_(observation_ids))
        quote_query = quote_query.where(QuoteLine.id.in_(observation_ids))
    elif all_pending:
        observation_query = observation_query.where(
            PriceObservation.normalization_status == "pending"
        )
        quote_query = quote_query.where(QuoteLine.normalization_status == "pending")
    else:
        has_filter = False
        if "canonical_item_id" in payload:
            canonical_item_id = _uuid_value(payload["canonical_item_id"], "canonical_item_id")
            observation_query = observation_query.where(
                PriceObservation.canonical_item_id == canonical_item_id
            )
            quote_query = quote_query.where(QuoteLine.canonical_item_id == canonical_item_id)
            has_filter = True
        if "supplier_id" in payload:
            supplier_id = _uuid_value(payload["supplier_id"], "supplier_id")
            observation_query = observation_query.where(PriceObservation.supplier_id == supplier_id)
            quote_query = quote_query.join(SupplierQuote).where(
                SupplierQuote.supplier_id == supplier_id
            )
            has_filter = True
        if "currency" in payload:
            currency = payload["currency"]
            if not isinstance(currency, str):
                raise ValueError("currency must be text")
            observation_query = observation_query.where(
                PriceObservation.currency == currency.upper()
            )
            quote_query = quote_query.where(QuoteLine.currency == currency.upper())
            has_filter = True
        if not has_filter:
            raise ValueError("normalization payload has no supported scope")

    observations = (
        await session.scalars(
            observation_query.order_by(PriceObservation.created_at, PriceObservation.id).limit(
                _BATCH_SIZE + 1
            )
        )
    ).all()
    quote_lines = (
        await session.scalars(
            quote_query.order_by(QuoteLine.created_at, QuoteLine.id).limit(_BATCH_SIZE + 1)
        )
    ).all()
    rows: list[Row] = [*observations, *quote_lines]
    rows.sort(key=lambda row: (row.created_at or datetime.min.replace(tzinfo=UTC), str(row.id)))
    return rows[: _BATCH_SIZE + 1]


async def _catalog_item_id(session: AsyncSession, row: Row) -> UUID | None:
    """The supplier item a price row came from, when it came from one."""

    if isinstance(row, QuoteLine):
        return row.catalog_item_id
    line = _SOURCE_LINES.get(row.source_type)
    if line is None:
        return None
    return await session.scalar(select(line.catalog_item_id).where(line.id == row.source_id))


async def _route_unresolved(
    session: AsyncSession,
    row: Row,
    result: Unresolved,
) -> None:
    """Create one deduplicated human review item per supported blocker."""

    if row.canonical_item_id is None:
        return
    for reason in result.reasons:
        kind = _REVIEW_KINDS.get(reason)
        if kind is None:
            continue
        subject_type = "canonical_item"
        subject_id = row.canonical_item_id
        dedupe_key = f"normalization:{kind}:{row.canonical_item_id}"
        if reason == "pack_unconfirmed" and row.item_pack_id is not None:
            # The pack confirmation action operates on an item_pack, while
            # the dedupe key remains canonical-item scoped across its rows.
            subject_type = "item_pack"
            subject_id = row.item_pack_id
        elif (
            reason == "pack_unconfirmed"
            and (catalog_item_id := await _catalog_item_id(session, row)) is not None
        ):
            # No pack at all (#759): Confirm pack gives this supplier item one,
            # so each supplier item of the canonical item gets its own review.
            subject_type = "catalog_item"
            subject_id = catalog_item_id
            dedupe_key = f"normalization:{kind}:catalog_item:{catalog_item_id}"
        elif reason == "tax_unknown" and isinstance(row, QuoteLine):
            # Tax confirmation updates the source quote line in place.
            subject_type = "quote_line"
            subject_id = row.id
        await route_to_review(
            session,
            kind=kind,
            subject_type=subject_type,
            subject_id=subject_id,
            reason=f"Normalization requires review: {reason}",
            dedupe_key=dedupe_key,
        )


async def _route_unmapped(session: AsyncSession, tenant_id: UUID) -> None:
    """Open one "map this item" review per catalog item whose rows wait (#672).

    Rows without a canonical item cannot normalize. Instead of skipping them
    silently, each catalog item they come from gets an item-match review item
    unless one already exists (the matching job may have filled its candidates).
    """

    unmapped = PriceObservation.canonical_item_id.is_(None)
    sources = (
        select(PurchaseOrderLine.catalog_item_id.label("catalog_item_id"))
        .join(PriceObservation, PriceObservation.source_id == PurchaseOrderLine.id)
        .where(PriceObservation.tenant_id == tenant_id, unmapped)
        .union_all(
            select(InvoiceLine.catalog_item_id.label("catalog_item_id"))
            .join(PriceObservation, PriceObservation.source_id == InvoiceLine.id)
            .where(PriceObservation.tenant_id == tenant_id, unmapped)
        )
        .subquery()
    )
    counts = (
        await session.execute(
            select(CatalogItem.id, CatalogItem.description, func.count())
            .join(sources, sources.c.catalog_item_id == CatalogItem.id)
            .where(CatalogItem.tenant_id == tenant_id, CatalogItem.canonical_item_id.is_(None))
            .group_by(CatalogItem.id, CatalogItem.description)
            .order_by(CatalogItem.id)
        )
    ).all()
    if not counts:
        return
    existing = set(
        (
            await session.scalars(
                select(ReviewItem.dedupe_key).where(
                    ReviewItem.tenant_id == tenant_id,
                    ReviewItem.dedupe_key.in_([f"item_match:{row[0]}" for row in counts]),
                )
            )
        ).all()
    )
    for catalog_item_id, description, rows in counts:
        key = f"item_match:{catalog_item_id}"
        if key in existing:
            continue
        await route_to_review(
            session,
            kind=ReviewKind.ITEM_MATCH.value,
            subject_type="catalog_item",
            subject_id=catalog_item_id,
            reason=(f"Map this item: {description} has {rows} price rows with no canonical item"),
            dedupe_key=key,
        )


async def _enqueue_continuation(session: AsyncSession, rows: Sequence[Row]) -> None:
    ids = [str(row.id) for row in rows]
    id_hash = sha256(",".join(ids).encode()).hexdigest()
    snapshot_date = datetime.now(UTC).date().isoformat()
    await enqueue(
        session,
        "normalize_observations",
        {"observation_ids": ids},
        f"normalize:continuation:{id_hash}:{snapshot_date}",
        tenant_id=current_tenant_id.get(),
    )


@job("normalize_observations")
async def normalize_observations(session: AsyncSession, payload: dict[str, object]) -> None:
    """Normalize up to 500 rows and queue continuation/opportunity work."""

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("normalize_observations requires tenant context")
    settings = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    if settings is None:
        raise RuntimeError(f"tenant settings missing for {tenant_id}")

    if payload.get("all_pending") is True:
        await _route_unmapped(session, tenant_id)
    rows = await _load_rows(session, payload)
    batch = rows[:_BATCH_SIZE]
    remaining = rows[_BATCH_SIZE:]
    fx = await fx_for_session(session, settings.base_currency)
    affected_items: set[UUID] = set()
    realizable_ids: list[UUID] = []
    for row in batch:
        result = await normalize_row(session, row, fx, settings.base_currency)
        if row.canonical_item_id is not None:
            affected_items.add(row.canonical_item_id)
        if isinstance(result, Unresolved):
            await _route_unresolved(session, row, result)
        elif isinstance(row, PriceObservation) and row.source_type in _REALIZABLE_SOURCE_TYPES:
            realizable_ids.append(row.id)

    for item_id in sorted(affected_items, key=str):
        await enqueue(
            session,
            "scan_opportunities",
            {"canonical_item_id": str(item_id)},
            await rerun_key(session, f"scan_opportunities:canonical_item:{item_id}"),
            tenant_id=tenant_id,
        )
    if realizable_ids:
        ids = sorted(str(i) for i in realizable_ids)
        id_hash = sha256(",".join(ids).encode()).hexdigest()
        await enqueue(
            session,
            "realize_savings",
            {"observation_ids": ids},
            f"realize_savings:{id_hash}",
            tenant_id=tenant_id,
        )
    if remaining:
        await _enqueue_continuation(session, remaining)


__all__ = ["normalize_observations"]
