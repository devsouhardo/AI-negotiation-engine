"""Read-only canonical-item price history queries."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, cast
from uuid import UUID

from sqlalchemy import Date, Numeric, and_, false, func, select
from sqlalchemy import cast as sql_cast
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.db.guard import current_tenant_id
from app.errors import NotFound
from app.models.item import CanonicalItem, ItemPack
from app.models.price_observation import NormalizationStatus, PriceObservation
from app.models.site import Site
from app.models.supplier import Supplier
from app.models.tenant_settings import TenantSettings
from app.schemas.price_history import (
    PriceHistory,
    PriceHistoryMonth,
    PriceHistoryObservation,
    PriceHistoryPack,
    PriceHistorySite,
    PriceHistorySupplier,
)

if TYPE_CHECKING:
    from decimal import Decimal


@dataclass(frozen=True, slots=True)
class PriceHistoryFilters:
    """Validated query filters for a canonical item's price history."""

    supplier_id: UUID | None = None
    site_id: UUID | None = None
    from_: datetime | None = None
    to: datetime | None = None
    limit: int = 100
    offset: int = 0
    tenant_id: UUID | None = None


def _reasons(detail: Mapping[str, object], status: str) -> list[str]:
    """Read normalization reasons without inventing data for other states."""

    if status != NormalizationStatus.UNRESOLVED.value:
        return []
    value = detail.get("reasons")
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [reason for reason in value if isinstance(reason, str)]
    return []


def _conditions(
    filters: PriceHistoryFilters,
    *,
    item_id: UUID,
    tenant_id: UUID,
    default_site_id: UUID | None,
    apply_default_site_filter: bool,
) -> list[ColumnElement[bool]]:
    """Build the shared tenant, item, and public filter predicates."""

    conditions: list[ColumnElement[bool]] = [
        PriceObservation.tenant_id == tenant_id,
        PriceObservation.canonical_item_id == item_id,
    ]
    if filters.supplier_id is not None:
        conditions.append(PriceObservation.supplier_id == filters.supplier_id)
    if filters.site_id is not None:
        conditions.append(PriceObservation.site_id == filters.site_id)
    elif apply_default_site_filter:
        if default_site_id is not None:
            conditions.append(PriceObservation.site_id == default_site_id)
        else:
            # A tenant with compare_across_sites disabled must have a default
            # site; an absent one cannot match the default-site filter.
            conditions.append(false())
    if filters.from_ is not None:
        conditions.append(PriceObservation.observed_at >= filters.from_)
    if filters.to is not None:
        conditions.append(PriceObservation.observed_at <= filters.to)
    return conditions


async def history(
    session: AsyncSession,
    item_id: UUID,
    filters: PriceHistoryFilters,
) -> PriceHistory:
    """Return observations and a SQL-computed monthly normalized-price series."""

    tenant_id = filters.tenant_id or current_tenant_id.get()
    item_conditions: list[ColumnElement[bool]] = [CanonicalItem.id == item_id]
    if tenant_id is not None:
        item_conditions.append(CanonicalItem.tenant_id == tenant_id)
    item_tenant_id = await session.scalar(select(CanonicalItem.tenant_id).where(*item_conditions))
    if item_tenant_id is None:
        raise NotFound(f"Canonical item {item_id} was not found")
    tenant_id = item_tenant_id

    default_site_id: UUID | None = None
    apply_default_site_filter = False
    if filters.site_id is None:
        settings = await session.scalar(
            select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
        )
        if settings is None or not settings.compare_across_sites:
            apply_default_site_filter = True
            default_site_id = await session.scalar(
                select(Site.id).where(
                    Site.tenant_id == tenant_id,
                    Site.is_default.is_(True),
                )
            )

    conditions = _conditions(
        filters,
        item_id=item_id,
        tenant_id=tenant_id,
        default_site_id=default_site_id,
        apply_default_site_filter=apply_default_site_filter,
    )
    total = int(
        await session.scalar(select(func.count(PriceObservation.id)).where(*conditions)) or 0
    )
    observation_rows = (
        await session.execute(
            select(PriceObservation, Supplier, ItemPack, Site)
            .join(
                Supplier,
                and_(
                    Supplier.id == PriceObservation.supplier_id,
                    Supplier.tenant_id == tenant_id,
                ),
            )
            .outerjoin(
                ItemPack,
                and_(
                    ItemPack.id == PriceObservation.item_pack_id,
                    ItemPack.tenant_id == tenant_id,
                ),
            )
            .outerjoin(
                Site,
                and_(Site.id == PriceObservation.site_id, Site.tenant_id == tenant_id),
            )
            .where(*conditions)
            .order_by(PriceObservation.observed_at.desc(), PriceObservation.id.desc())
            .limit(filters.limit)
            .offset(filters.offset)
        )
    ).all()

    observations: list[PriceHistoryObservation] = []
    for row in observation_rows:
        observation = cast("PriceObservation", row[0])
        supplier = cast("Supplier", row[1])
        pack = cast("ItemPack | None", row[2])
        site = cast("Site | None", row[3])
        detail = observation.normalization_detail
        observations.append(
            PriceHistoryObservation(
                id=observation.id,
                observed_at=observation.observed_at,
                supplier=PriceHistorySupplier(id=supplier.id, name=supplier.name),
                source_type=observation.source_type,
                source_ref=observation.source_id,
                quoted_price=observation.quoted_price,
                quoted_unit=observation.quoted_unit,
                pack=(
                    None
                    if pack is None
                    else PriceHistoryPack(
                        id=pack.id,
                        pack_name=pack.pack_name,
                        units_per_pack=pack.units_per_pack,
                        confirmed=pack.confirmed,
                    )
                ),
                currency=observation.currency,
                tax_included=observation.tax_included,
                incoterm=observation.incoterm,
                site=(
                    None
                    if site is None
                    else PriceHistorySite(
                        id=site.id,
                        name=site.name,
                        country=site.country,
                        is_default=site.is_default,
                    )
                ),
                normalized_unit_price=observation.normalized_unit_price,
                normalization_status=observation.normalization_status,
                unresolved_reasons=_reasons(detail, observation.normalization_status),
            )
        )

    month = sql_cast(func.date_trunc("month", PriceObservation.observed_at), Date).label("month")
    minimum = sql_cast(func.min(PriceObservation.normalized_unit_price), Numeric(18, 6)).label(
        "min"
    )
    median = sql_cast(
        func.percentile_cont(0.5).within_group(PriceObservation.normalized_unit_price),
        Numeric(18, 6),
    ).label("median")
    monthly_rows = (
        await session.execute(
            select(month, minimum, median, func.count(PriceObservation.id).label("count"))
            .where(
                *conditions,
                PriceObservation.normalization_status == NormalizationStatus.NORMALIZED.value,
                PriceObservation.normalized_unit_price.is_not(None),
            )
            .group_by(month)
            .order_by(month)
        )
    ).all()
    monthly = [
        PriceHistoryMonth(
            month=cast("date", row[0]),
            min=cast("Decimal", row[1]),
            median=cast("Decimal", row[2]),
            count=int(row[3]),
        )
        for row in monthly_rows
    ]
    return PriceHistory(
        observations=observations,
        total=total,
        limit=filters.limit,
        offset=filters.offset,
        monthly=monthly,
    )


__all__ = ["PriceHistoryFilters", "history"]
