"""Tenant-scoped RFQ and RFQ-line endpoints."""

from datetime import UTC, datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.provider import Provider
from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import Conflict, NotFound
from app.models.item import CanonicalItem
from app.models.negotiation import NegotiationMessage
from app.models.rfq import Rfq, RfqLine, RfqStatus
from app.models.tenant import Tenant
from app.routers.purchase_requests import request_or_404
from app.schemas.rfq import (
    RfqCreate,
    RfqDraftOut,
    RfqFromPurchaseRequestCreate,
    RfqLineCreate,
    RfqLineOut,
    RfqOut,
    RfqPage,
)
from app.services import rfq as rfq_service
from app.services.audit import audit, snapshot

router = APIRouter(prefix="/rfqs", tags=["rfqs"])
purchase_request_router = APIRouter(prefix="/purchase-requests", tags=["rfqs"])


async def _rfq_or_404(session: AsyncSession, rfq_id: UUID) -> Rfq:
    rfq = await session.scalar(select(Rfq).options(selectinload(Rfq.lines)).where(Rfq.id == rfq_id))
    if rfq is None:
        raise NotFound(f"RFQ {rfq_id} was not found")
    return rfq


def _line_conflict(rfq_id: UUID, line_no: int) -> Conflict:
    return Conflict(
        f"RFQ {rfq_id} already has a line numbered {line_no}",
        type="rfq_line_exists",
        title="RFQ line already exists",
    )


async def _insert_line(session: AsyncSession, line: RfqLine) -> None:
    item = await session.scalar(
        select(CanonicalItem).where(CanonicalItem.id == line.canonical_item_id)
    )
    if item is None:
        raise NotFound(f"Canonical item {line.canonical_item_id} was not found")
    existing = await session.scalar(
        select(RfqLine).where(RfqLine.rfq_id == line.rfq_id, RfqLine.line_no == line.line_no)
    )
    if existing is not None:
        raise _line_conflict(line.rfq_id, line.line_no)
    try:
        async with session.begin_nested():
            session.add(line)
            await session.flush()
    except IntegrityError as exc:
        existing = await session.scalar(
            select(RfqLine).where(RfqLine.rfq_id == line.rfq_id, RfqLine.line_no == line.line_no)
        )
        if existing is not None:
            raise _line_conflict(line.rfq_id, line.line_no) from exc
        raise


@router.get("", response_model=RfqPage)
async def list_rfqs(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    status: RfqStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
) -> RfqPage:
    """List RFQs, optionally restricted to one status."""

    filters = [] if status is None else [Rfq.status == status.value]
    total = int(await session.scalar(select(func.count()).select_from(Rfq).where(*filters)) or 0)
    rfqs = (
        await session.scalars(
            select(Rfq)
            .options(selectinload(Rfq.lines))
            .where(*filters)
            .order_by(Rfq.created_at.desc(), Rfq.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return RfqPage(
        items=[RfqOut.model_validate(rfq) for rfq in rfqs],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=RfqOut, status_code=201)
async def create_rfq(
    payload: RfqCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Rfq:
    """Create an RFQ, in draft status, with any inline lines."""

    rfq = Rfq.new(
        tenant_id=principal.tenant_id,
        title=payload.title,
        purchase_request_id=payload.purchase_request_id,
        due_at=payload.due_at,
    )
    session.add(rfq)
    await session.flush()
    for line in payload.lines:
        await _insert_line(
            session,
            RfqLine.new(
                tenant_id=principal.tenant_id,
                rfq_id=rfq.id,
                line_no=line.line_no,
                canonical_item_id=line.canonical_item_id,
                quantity=line.quantity,
                unit=line.unit,
                site_id=line.site_id,
            ),
        )
    await session.refresh(rfq)
    await audit(
        session,
        action="rfq.create",
        entity_type="rfq",
        entity_id=rfq.id,
        after=cast("dict[str, object]", snapshot(rfq)),
        actor=principal,
    )
    await session.flush()
    return await _rfq_or_404(session, rfq.id)


@router.get("/{rfq_id}", response_model=RfqOut)
async def get_rfq(
    rfq_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Rfq:
    """Return an RFQ and all tenant-visible lines."""

    return await _rfq_or_404(session, rfq_id)


@router.post("/{rfq_id}/lines", response_model=RfqLineOut, status_code=201)
async def add_line(
    rfq_id: UUID,
    payload: RfqLineCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> RfqLine:
    """Add a line to an existing RFQ."""

    rfq = await _rfq_or_404(session, rfq_id)
    line = RfqLine.new(
        tenant_id=principal.tenant_id,
        rfq_id=rfq.id,
        line_no=payload.line_no,
        canonical_item_id=payload.canonical_item_id,
        quantity=payload.quantity,
        unit=payload.unit,
        site_id=payload.site_id,
    )
    await _insert_line(session, line)
    await session.refresh(line)
    await audit(
        session,
        action="rfq_line.create",
        entity_type="rfq_line",
        entity_id=line.id,
        after=cast("dict[str, object]", snapshot(line)),
        actor=principal,
    )
    await session.flush()
    return line


@router.post("/{rfq_id}/mark-sent", response_model=RfqOut)
async def mark_rfq_sent(
    rfq_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Rfq:
    """Record the buyer's own confirmation that they sent every draft."""

    rfq = await _rfq_or_404(session, rfq_id)
    before = snapshot(rfq)
    rfq.status = RfqStatus.SENT.value
    rfq.sent_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(rfq)
    await audit(
        session,
        action="rfq.mark_sent",
        entity_type="rfq",
        entity_id=rfq.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(rfq)),
        actor=principal,
    )
    await session.flush()
    return rfq


@router.get("/{rfq_id}/drafts", response_model=list[RfqDraftOut])
async def list_rfq_drafts(
    rfq_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> list[RfqDraftOut]:
    """List every supplier draft an RFQ has, each with a fresh ``mailto:``."""

    rfq = await _rfq_or_404(session, rfq_id)
    tenant = await session.get(Tenant, principal.tenant_id)
    tenant_name = tenant.name if tenant is not None else ""
    messages = (
        await session.scalars(
            select(NegotiationMessage)
            .where(NegotiationMessage.rfq_id == rfq.id)
            .order_by(NegotiationMessage.created_at, NegotiationMessage.id)
        )
    ).all()
    views = [await rfq_service.draft_view(session, message, tenant_name) for message in messages]
    return [
        RfqDraftOut(
            id=view.message.id,
            tenant_id=view.message.tenant_id,
            rfq_id=rfq.id,
            supplier_id=cast("UUID", view.message.supplier_id),
            to=view.to,
            subject=view.subject,
            body=view.message.body,
            mailto_url=view.mailto_url,
            status=view.message.status,
            created_at=view.message.created_at,
        )
        for view in views
    ]


@purchase_request_router.post("/{request_id}/rfq", response_model=RfqOut, status_code=201)
async def create_rfq_from_purchase_request(
    request_id: UUID,
    payload: RfqFromPurchaseRequestCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Rfq:
    """Turn a purchase request into an RFQ, with one draft per selected supplier."""

    request = await request_or_404(session, request_id)
    tenant = await session.get(Tenant, principal.tenant_id)
    tenant_name = tenant.name if tenant is not None else ""
    rfq = await rfq_service.create_rfq(
        session,
        tenant_id=principal.tenant_id,
        tenant_name=tenant_name,
        request=request,
        supplier_ids=payload.supplier_ids,
        needed_by=payload.needed_by,
        notes=payload.notes,
        provider=Provider(session=session, call_kind="request"),
        actor=principal,
    )
    return await _rfq_or_404(session, rfq.id)


__all__ = ["purchase_request_router", "router"]
