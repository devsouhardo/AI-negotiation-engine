"""What a supplier has priced: each item's latest observation, as quoted and as stored."""

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Numeric, case, func, select
from sqlalchemy import cast as sql_cast
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.errors import NotFound
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem, ItemPack
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.quote import QuoteLine, SupplierQuote
from app.models.supplier import Supplier
from app.schemas.supplier import SupplierPrice, SupplierPricePack

if TYPE_CHECKING:
    from decimal import Decimal

TREND_MONTHS = 8


async def supplier_prices(session: AsyncSession, supplier_id: UUID) -> list[SupplierPrice]:
    """One row per item the supplier priced, newest price first; RLS scopes it to the tenant.

    Every number is a stored value: the quoted price as written, the normalized unit price
    the normalization job wrote (None with its reasons while unresolved), and SQL monthly
    medians for the trend. Nothing is derived here.
    """

    if await session.scalar(select(Supplier.id).where(Supplier.id == supplier_id)) is None:
        raise NotFound(f"Supplier {supplier_id} was not found")

    latest = (
        select(PriceObservation)
        .where(
            PriceObservation.supplier_id == supplier_id,
            PriceObservation.canonical_item_id.is_not(None),
        )
        .distinct(PriceObservation.canonical_item_id)
        .order_by(
            PriceObservation.canonical_item_id,
            PriceObservation.observed_at.desc(),
            PriceObservation.id.desc(),
        )
        .subquery()
    )
    observation = aliased(PriceObservation, latest)
    quote_document = (
        select(SupplierQuote.document_id)
        .join(QuoteLine, QuoteLine.supplier_quote_id == SupplierQuote.id)
        .where(QuoteLine.id == observation.source_id)
        .scalar_subquery()
    )
    invoice_document = (
        select(Invoice.document_id)
        .join(InvoiceLine, InvoiceLine.invoice_id == Invoice.id)
        .where(InvoiceLine.id == observation.source_id)
        .scalar_subquery()
    )
    document_id = case(
        (observation.source_type == SourceType.QUOTE.value, quote_document),
        (observation.source_type == SourceType.INVOICE.value, invoice_document),
        else_=None,
    )
    rows = (
        await session.execute(
            select(observation, CanonicalItem, ItemPack, document_id.label("document_id"))
            .join(CanonicalItem, CanonicalItem.id == observation.canonical_item_id)
            .outerjoin(ItemPack, ItemPack.id == observation.item_pack_id)
            .order_by(observation.observed_at.desc(), observation.id.desc())
        )
    ).all()

    month = func.date_trunc("month", PriceObservation.observed_at)
    median = sql_cast(
        func.percentile_cont(0.5).within_group(PriceObservation.normalized_unit_price),
        Numeric(18, 6),
    )
    trends: dict[UUID, list[Decimal]] = {}
    for item_id, value in await session.execute(
        select(PriceObservation.canonical_item_id, median)
        .where(
            PriceObservation.supplier_id == supplier_id,
            PriceObservation.canonical_item_id.is_not(None),
            PriceObservation.normalization_status == NormalizationStatus.NORMALIZED.value,
            PriceObservation.normalized_unit_price.is_not(None),
        )
        .group_by(PriceObservation.canonical_item_id, month)
        .order_by(PriceObservation.canonical_item_id, month)
    ):
        trends.setdefault(item_id, []).append(value)

    return [
        SupplierPrice(
            canonical_item_id=item.id,
            item_name=item.name,
            base_unit=item.base_unit,
            observation_id=row.id,
            observed_at=row.observed_at,
            source_type=SourceType(row.source_type),
            document_id=document,
            quoted_price=row.quoted_price,
            quoted_unit=row.quoted_unit,
            currency=row.currency,
            pack=(
                None
                if pack is None
                else SupplierPricePack(
                    id=pack.id,
                    pack_name=pack.pack_name,
                    units_per_pack=pack.units_per_pack,
                    confirmed=pack.confirmed,
                )
            ),
            normalized_unit_price=row.normalized_unit_price,
            normalization_status=NormalizationStatus(row.normalization_status),
            unresolved_reasons=(
                list(row.unresolved_reasons)
                if row.normalization_status == NormalizationStatus.UNRESOLVED.value
                else []
            ),
            trend=trends.get(item.id, [])[-TREND_MONTHS:],
        )
        for row, item, pack, document in rows
    ]


__all__ = ["TREND_MONTHS", "supplier_prices"]
