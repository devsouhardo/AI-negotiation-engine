"""Tenant-scoped supplier-quote and quote-line endpoints."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import Conflict, NotFound, ValidationFailed
from app.models.quote import QuoteLine, QuoteStatus, SupplierQuote
from app.models.rfq import Rfq, RfqLine
from app.models.supplier import Supplier
from app.schemas.quote import (
    QuoteCreate,
    QuoteLineCreate,
    QuoteOut,
    QuotePage,
    QuotePatch,
)
from app.services.audit import audit, snapshot
from app.services.sites import default_site

router = APIRouter(prefix="/quotes", tags=["quotes"])


async def _quote_or_404(session: AsyncSession, quote_id: UUID) -> SupplierQuote:
    quote = await session.scalar(
        select(SupplierQuote)
        .options(selectinload(SupplierQuote.lines))
        .where(SupplierQuote.id == quote_id)
    )
    if quote is None:
        raise NotFound(f"Supplier quote {quote_id} was not found")
    return quote


def _quote_conflict(existing: SupplierQuote) -> Conflict:
    return Conflict(
        f"Supplier quote already exists with id {existing.id}",
        type="quote_exists",
        title="Supplier quote already exists",
    )


def _rfq_line_mismatch(rfq_line_id: UUID) -> ValidationFailed:
    return ValidationFailed(
        f"RFQ line {rfq_line_id} does not belong to this quote's RFQ",
        type="rfq_line_mismatch",
        title="RFQ line does not belong to this RFQ",
    )


async def _existing_by_reference(
    session: AsyncSession, supplier_id: UUID, reference: str
) -> SupplierQuote | None:
    existing = await session.scalar(
        select(SupplierQuote).where(
            SupplierQuote.supplier_id == supplier_id,
            SupplierQuote.reference == reference,
        )
    )
    return existing


async def _insert_quote(session: AsyncSession, quote: SupplierQuote) -> None:
    if quote.reference is not None:
        existing = await _existing_by_reference(session, quote.supplier_id, quote.reference)
        if existing is not None:
            raise _quote_conflict(existing)
    try:
        async with session.begin_nested():
            session.add(quote)
            await session.flush()
    except IntegrityError as exc:
        if quote.reference is not None:
            existing = await _existing_by_reference(session, quote.supplier_id, quote.reference)
            if existing is not None:
                raise _quote_conflict(existing) from exc
        raise


async def _validated_rfq_line_id(
    session: AsyncSession, quote: SupplierQuote, line: QuoteLineCreate
) -> UUID | None:
    if line.rfq_line_id is None:
        return None
    rfq_line = await session.scalar(select(RfqLine).where(RfqLine.id == line.rfq_line_id))
    if rfq_line is None or quote.rfq_id is None or rfq_line.rfq_id != quote.rfq_id:
        raise _rfq_line_mismatch(line.rfq_line_id)
    return line.rfq_line_id


async def _add_line(
    session: AsyncSession,
    quote: SupplierQuote,
    line: QuoteLineCreate,
    default_site_id: UUID | None = None,
) -> QuoteLine:
    rfq_line_id = await _validated_rfq_line_id(session, quote, line)
    quote_line = QuoteLine.new(
        tenant_id=quote.tenant_id,
        supplier_quote_id=quote.id,
        rfq_line_id=rfq_line_id,
        line_no=line.line_no,
        line_type=line.line_type,
        supplier_description=line.supplier_description,
        supplier_sku=line.supplier_sku,
        catalog_item_id=line.catalog_item_id,
        canonical_item_id=line.canonical_item_id,
        quoted_price=line.quoted_price,
        quoted_unit=line.quoted_unit,
        pack_name=line.pack_name,
        pack_qty_claimed=line.pack_qty_claimed,
        item_pack_id=line.item_pack_id,
        quantity=line.quantity,
        min_quantity=line.min_quantity,
        currency=line.currency,
        tax_included=line.tax_included,
        tax_rate=line.tax_rate,
        freight_amount=line.freight_amount,
        discount_amount=line.discount_amount,
        discount_pct=line.discount_pct,
        incoterm=None if line.incoterm is None else line.incoterm.value,
        payment_terms=line.payment_terms,
        site_id=line.site_id if line.site_id is not None else default_site_id,
        effective_date=line.effective_date,
        evidence_document_id=line.evidence_document_id,
        evidence_page=line.evidence_page,
        evidence_span=line.evidence_span,
        evidence_offsets=(
            None if line.evidence_offsets is None else line.evidence_offsets.model_dump()
        ),
        extraction_confidence=line.extraction_confidence,
    )
    session.add(quote_line)
    await session.flush()
    return quote_line


@router.get("", response_model=QuotePage)
async def list_quotes(  # noqa: PLR0913, PLR0917 -- lists filter on every quote foreign key
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    rfq_id: UUID | None = None,
    supplier_id: UUID | None = None,
    status: QuoteStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
) -> QuotePage:
    """List supplier quotes, optionally filtered by RFQ, supplier or status."""

    filters = []
    if rfq_id is not None:
        filters.append(SupplierQuote.rfq_id == rfq_id)
    if supplier_id is not None:
        filters.append(SupplierQuote.supplier_id == supplier_id)
    if status is not None:
        filters.append(SupplierQuote.status == status.value)
    total = int(
        await session.scalar(select(func.count()).select_from(SupplierQuote).where(*filters)) or 0
    )
    quotes = (
        await session.scalars(
            select(SupplierQuote)
            .options(selectinload(SupplierQuote.lines))
            .where(*filters)
            .order_by(SupplierQuote.created_at.desc(), SupplierQuote.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return QuotePage(
        items=[QuoteOut.model_validate(quote) for quote in quotes],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=QuoteOut, status_code=201)
async def create_quote(
    payload: QuoteCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> SupplierQuote:
    """Create a supplier quote, with any inline lines, exactly as quoted."""

    if await session.scalar(select(Supplier.id).where(Supplier.id == payload.supplier_id)) is None:
        raise NotFound(f"Supplier {payload.supplier_id} was not found")
    if (
        payload.rfq_id is not None
        and await session.scalar(select(Rfq.id).where(Rfq.id == payload.rfq_id)) is None
    ):
        raise NotFound(f"RFQ {payload.rfq_id} was not found")

    quote = SupplierQuote.new(
        tenant_id=principal.tenant_id,
        supplier_id=payload.supplier_id,
        rfq_id=payload.rfq_id,
        document_id=payload.document_id,
        reference=payload.reference,
        quoted_at=payload.quoted_at,
        valid_until=payload.valid_until,
        currency=payload.currency,
    )
    await _insert_quote(session, quote)
    default_site_id = None
    if any(line.site_id is None for line in payload.lines):
        default_site_id = (await default_site(session, quote.tenant_id)).id
    for line in payload.lines:
        await _add_line(session, quote, line, default_site_id)
    from app.services.normalization import enqueue_renormalize  # noqa: PLC0415

    await enqueue_renormalize(session, supplier_id=quote.supplier_id)
    await session.refresh(quote)
    await audit(
        session,
        action="quote.create",
        entity_type="supplier_quote",
        entity_id=quote.id,
        after=cast("dict[str, object]", snapshot(quote)),
        actor=principal,
    )
    await session.flush()
    return await _quote_or_404(session, quote.id)


@router.get("/{quote_id}", response_model=QuoteOut)
async def get_quote(
    quote_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> SupplierQuote:
    """Return a supplier quote and all tenant-visible lines."""

    return await _quote_or_404(session, quote_id)


@router.patch("/{quote_id}", response_model=QuoteOut)
async def patch_quote(
    quote_id: UUID,
    payload: QuotePatch,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> SupplierQuote:
    """Update a supplier quote's status. sent_at and 'sent' are set elsewhere."""

    quote = await _quote_or_404(session, quote_id)
    before = snapshot(quote)
    quote.status = payload.status.value
    await session.flush()
    await session.refresh(quote)
    await audit(
        session,
        action="quote.update",
        entity_type="supplier_quote",
        entity_id=quote.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(quote)),
        actor=principal,
    )
    await session.flush()
    return quote


__all__ = ["router"]
