"""Tenant-scoped purchase-order endpoints."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import NotFound
from app.models.purchase import PurchaseOrder
from app.schemas.purchase import PurchaseOrderCreate, PurchaseOrderOut
from app.services.purchase_orders import create_purchase_order

router = APIRouter(prefix="/purchase-orders", tags=["purchase-orders"])


async def _order_or_404(session: AsyncSession, order_id: UUID) -> PurchaseOrder:
    order = await session.scalar(
        select(PurchaseOrder)
        .options(selectinload(PurchaseOrder.lines))
        .where(PurchaseOrder.id == order_id)
    )
    if order is None:
        raise NotFound(f"Purchase order {order_id} was not found")
    return order


@router.post("", response_model=PurchaseOrderOut, status_code=201)
async def create_purchase_order_route(
    payload: PurchaseOrderCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    response: Response,
) -> PurchaseOrder:
    """Create a purchase order or replay an identical payload."""

    order, created = await create_purchase_order(session, principal, payload)
    await session.refresh(order)
    for line in order.lines:
        await session.refresh(line)
    if not created:
        response.status_code = 200
        response.headers["X-Idempotent-Replay"] = "true"
    return order


@router.get("", response_model=list[PurchaseOrderOut])
async def list_purchase_orders(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    supplier_id: Annotated[UUID | None, Query()] = None,
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
) -> list[PurchaseOrder]:
    """List orders with optional supplier and inclusive date filters."""

    statement = (
        select(PurchaseOrder)
        .options(selectinload(PurchaseOrder.lines))
        .order_by(PurchaseOrder.ordered_at.desc(), PurchaseOrder.id.desc())
    )
    if supplier_id is not None:
        statement = statement.where(PurchaseOrder.supplier_id == supplier_id)
    if since is not None:
        statement = statement.where(PurchaseOrder.ordered_at >= since)
    if until is not None:
        statement = statement.where(PurchaseOrder.ordered_at <= until)
    return list((await session.scalars(statement)).all())


@router.get("/{order_id}", response_model=PurchaseOrderOut)
async def get_purchase_order(
    order_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> PurchaseOrder:
    """Return one tenant-visible purchase order with its lines."""

    return await _order_or_404(session, order_id)


__all__ = ["router"]
