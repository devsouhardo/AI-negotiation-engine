"""Tenant-scoped purchase-request endpoints."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import Conflict, NotFound
from app.models.item import CanonicalItem
from app.models.purchase import (
    PurchaseRequest,
    PurchaseRequestLine,
    PurchaseRequestStatus,
)
from app.schemas.purchase import (
    PurchaseRequestCreate,
    PurchaseRequestOut,
    PurchaseRequestPatch,
)
from app.services.audit import audit, snapshot

router = APIRouter(prefix="/purchase-requests", tags=["purchase-requests"])

_LEGAL_TRANSITIONS: dict[PurchaseRequestStatus, set[PurchaseRequestStatus]] = {
    PurchaseRequestStatus.DRAFT: {
        PurchaseRequestStatus.OPEN,
        PurchaseRequestStatus.CANCELLED,
    },
    PurchaseRequestStatus.OPEN: {
        PurchaseRequestStatus.CLOSED,
        PurchaseRequestStatus.CANCELLED,
    },
}


async def request_or_404(session: AsyncSession, request_id: UUID) -> PurchaseRequest:
    request = await session.scalar(
        select(PurchaseRequest)
        .options(selectinload(PurchaseRequest.lines))
        .where(PurchaseRequest.id == request_id)
    )
    if request is None:
        raise NotFound(f"Purchase request {request_id} was not found")
    return request


async def _validate_canonical_items(
    session: AsyncSession,
    payload: PurchaseRequestCreate,
) -> None:
    for line in payload.lines:
        if line.canonical_item_id is None:
            continue
        item = await session.scalar(
            select(CanonicalItem).where(CanonicalItem.id == line.canonical_item_id)
        )
        if item is None:
            raise NotFound(f"Canonical item {line.canonical_item_id} was not found")


@router.post("", response_model=PurchaseRequestOut, status_code=201)
async def create_purchase_request(
    payload: PurchaseRequestCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> PurchaseRequest:
    """Create a draft purchase request owned by the authenticated requester."""

    await _validate_canonical_items(session, payload)
    request = PurchaseRequest.new(
        tenant_id=principal.tenant_id,
        requester_user_id=principal.user_id,
        needed_by=payload.needed_by,
        notes=payload.notes,
    )
    request.lines = [
        PurchaseRequestLine.new(
            tenant_id=principal.tenant_id,
            purchase_request_id=request.id,
            line_no=line_no,
            canonical_item_id=line.canonical_item_id,
            description=line.description,
            quantity=line.quantity,
            unit=line.unit,
            site_id=line.site_id,
        )
        for line_no, line in enumerate(payload.lines, start=1)
    ]
    session.add(request)
    await session.flush()
    await session.refresh(request)
    for line in request.lines:
        await session.refresh(line)
    await audit(
        session,
        action="purchase_request.create",
        entity_type="purchase_request",
        entity_id=request.id,
        after=cast("dict[str, object]", snapshot(request)),
        actor=principal,
    )
    await session.flush()
    return request


@router.get("", response_model=list[PurchaseRequestOut])
async def list_purchase_requests(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    status: Annotated[PurchaseRequestStatus | None, Query()] = None,
) -> list[PurchaseRequest]:
    """List purchase requests, optionally filtered by lifecycle status."""

    statement = (
        select(PurchaseRequest)
        .options(selectinload(PurchaseRequest.lines))
        .order_by(PurchaseRequest.created_at.desc(), PurchaseRequest.id.desc())
    )
    if status is not None:
        statement = statement.where(PurchaseRequest.status == status.value)
    return list((await session.scalars(statement)).all())


@router.get("/{request_id}", response_model=PurchaseRequestOut)
async def get_purchase_request(
    request_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> PurchaseRequest:
    """Return one tenant-visible purchase request with its lines."""

    return await request_or_404(session, request_id)


@router.patch("/{request_id}", response_model=PurchaseRequestOut)
async def patch_purchase_request(
    request_id: UUID,
    payload: PurchaseRequestPatch,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> PurchaseRequest:
    """Apply one named legal status transition and audit it."""

    request = await request_or_404(session, request_id)
    current = PurchaseRequestStatus(request.status)
    target = PurchaseRequestStatus(payload.status)
    if target not in _LEGAL_TRANSITIONS.get(current, set()):
        raise Conflict(
            f"Cannot transition purchase request from {current.value} to {target.value}",
            type="invalid_transition",
            title="Invalid purchase-request transition",
        )
    before = snapshot(request)
    request.status = target.value
    await session.flush()
    await session.refresh(request)
    await audit(
        session,
        action="purchase_request.status",
        entity_type="purchase_request",
        entity_id=request.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(request)),
        actor=principal,
    )
    await session.flush()
    return request


__all__ = ["request_or_404", "router"]
