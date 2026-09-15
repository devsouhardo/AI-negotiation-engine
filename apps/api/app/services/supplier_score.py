"""SQL aggregation of deterministic supplier-score inputs."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import Date, Numeric, and_, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.models.enums import LineType
from app.models.invoice import Invoice, InvoiceLine
from app.models.price_observation import NormalizationStatus, PriceObservation
from app.models.purchase import PurchaseOrder, PurchaseOrderLine
from app.models.quote import SupplierQuote
from app.models.rfq import Rfq
from app.models.supplier import Supplier
from app.models.supplier_score import supplier_score_history
from app.rules.supplier_score import ScoreInputs

__all__ = ["gather_inputs", "supplier_score_history"]

_ONE_PERCENT = Decimal("0.01")
_ZERO = Decimal("0")


def _decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return Decimal(value)
    return Decimal(str(value))


async def _price_ratio(session: AsyncSession, tenant_id: UUID, supplier_id: UUID) -> Decimal | None:
    """Return the supplier/category median ratio, aggregated in PostgreSQL."""

    medians = (
        select(
            PriceObservation.canonical_item_id.label("canonical_item_id"),
            func.percentile_cont(Decimal("0.5"))
            .within_group(PriceObservation.normalized_unit_price)
            .label("category_median"),
        )
        .where(
            PriceObservation.tenant_id == tenant_id,
            PriceObservation.canonical_item_id.is_not(None),
            PriceObservation.normalized_unit_price.is_not(None),
            PriceObservation.normalization_status == NormalizationStatus.NORMALIZED.value,
        )
        .group_by(PriceObservation.canonical_item_id)
        .subquery()
    )
    statement = (
        select(
            func.avg(PriceObservation.normalized_unit_price / medians.c.category_median).label(
                "price_ratio"
            )
        )
        .join(
            medians,
            medians.c.canonical_item_id == PriceObservation.canonical_item_id,
        )
        .where(
            PriceObservation.tenant_id == tenant_id,
            PriceObservation.supplier_id == supplier_id,
            PriceObservation.normalized_unit_price.is_not(None),
            PriceObservation.normalization_status == NormalizationStatus.NORMALIZED.value,
            medians.c.category_median > _ZERO,
        )
    )
    return _decimal(await session.scalar(statement))


async def _accuracy_rate(
    session: AsyncSession, tenant_id: UUID, supplier_id: UUID
) -> Decimal | None:
    """Return the mismatch fraction for invoice lines with a matching PO line."""

    price_mismatch = func.abs(InvoiceLine.unit_price - PurchaseOrderLine.unit_price) > (
        func.abs(PurchaseOrderLine.unit_price) * _ONE_PERCENT
    )
    statement = (
        select(
            (
                cast(
                    func.count(
                        func.distinct(case((price_mismatch, InvoiceLine.id))),
                    ),
                    Numeric(18, 6),
                )
                / func.nullif(func.count(func.distinct(InvoiceLine.id)), 0)
            ).label("mismatch_rate")
        )
        .select_from(InvoiceLine)
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .outerjoin(
            PurchaseOrder,
            and_(
                PurchaseOrder.tenant_id == tenant_id,
                PurchaseOrder.supplier_id == supplier_id,
                PurchaseOrder.ordered_at <= Invoice.issued_at,
            ),
        )
        .outerjoin(
            PurchaseOrderLine,
            and_(
                PurchaseOrderLine.purchase_order_id == PurchaseOrder.id,
                PurchaseOrderLine.catalog_item_id == InvoiceLine.catalog_item_id,
                PurchaseOrderLine.unit == InvoiceLine.unit,
            ),
        )
        .where(
            Invoice.tenant_id == tenant_id,
            Invoice.supplier_id == supplier_id,
            InvoiceLine.tenant_id == tenant_id,
            InvoiceLine.line_type == LineType.GOODS.value,
            PurchaseOrderLine.id.is_not(None),
        )
    )
    return _decimal(await session.scalar(statement))


async def _response_days(
    session: AsyncSession, tenant_id: UUID, supplier_id: UUID
) -> Decimal | None:
    """Return average calendar days from RFQ send to quote receipt."""

    statement = (
        select(
            func.avg(cast(SupplierQuote.quoted_at, Date) - cast(Rfq.sent_at, Date)).label(
                "response_days"
            )
        )
        .join(Rfq, Rfq.id == SupplierQuote.rfq_id)
        .where(
            SupplierQuote.tenant_id == tenant_id,
            SupplierQuote.supplier_id == supplier_id,
            Rfq.tenant_id == tenant_id,
            Rfq.sent_at.is_not(None),
        )
    )
    return _decimal(await session.scalar(statement))


async def gather_inputs(session: AsyncSession, supplier_id: UUID) -> ScoreInputs:
    """Gather one supplier's score metrics inside the active tenant context."""

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("gather_inputs requires with_tenant()")
    supplier_exists = await session.scalar(
        select(Supplier.id).where(Supplier.id == supplier_id, Supplier.tenant_id == tenant_id)
    )
    if supplier_exists is None:
        raise ValueError(f"supplier {supplier_id} is not in tenant {tenant_id}")

    price_ratio, mismatch_rate, response_days = (
        await _price_ratio(session, tenant_id, supplier_id),
        await _accuracy_rate(session, tenant_id, supplier_id),
        await _response_days(session, tenant_id, supplier_id),
    )
    has_data = any(value is not None for value in (price_ratio, mismatch_rate, response_days))
    # Contract-breach anomalies are owned by #238. Until that data exists,
    # there is no penalty for a supplier with other score evidence. Keeping the
    # component missing for a supplier with no evidence prevents a false 100.
    return ScoreInputs(
        price_ratio=price_ratio,
        mismatch_rate=mismatch_rate,
        response_days=response_days,
        open_contract_breaches=_ZERO if has_data else None,
    )


__all__ = ["gather_inputs", "supplier_score_history"]
