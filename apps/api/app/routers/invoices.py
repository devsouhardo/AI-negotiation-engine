"""Tenant-scoped invoice and invoice-line endpoints."""

from datetime import date
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import Conflict, NotFound, ValidationFailed
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CatalogItem
from app.models.supplier import Supplier
from app.schemas.invoice import (
    InvoiceCreate,
    InvoiceLineCreate,
    InvoiceOut,
    InvoicePage,
    InvoicePatch,
)
from app.services.audit import audit, snapshot
from app.services.sites import default_site

router = APIRouter(prefix="/invoices", tags=["invoices"])


def _invoice_conflict(existing: Invoice) -> Conflict:
    return Conflict(
        f"Invoice already exists with id {existing.id}",
        type="invoice_exists",
        title="Invoice already exists",
    )


async def _invoice_or_404(session: AsyncSession, invoice_id: UUID) -> Invoice:
    invoice = await session.scalar(
        select(Invoice).options(selectinload(Invoice.lines)).where(Invoice.id == invoice_id)
    )
    if invoice is None:
        raise NotFound(f"Invoice {invoice_id} was not found")
    return invoice


async def _insert_invoice(session: AsyncSession, invoice: Invoice) -> None:
    """Insert an invoice while retaining a useful duplicate conflict."""

    existing = await session.scalar(
        select(Invoice).where(
            Invoice.supplier_id == invoice.supplier_id,
            Invoice.invoice_number == invoice.invoice_number,
        )
    )
    if existing is not None:
        raise _invoice_conflict(existing)
    try:
        async with session.begin_nested():
            session.add(invoice)
            await session.flush()
    except IntegrityError as exc:
        existing = await session.scalar(
            select(Invoice).where(
                Invoice.supplier_id == invoice.supplier_id,
                Invoice.invoice_number == invoice.invoice_number,
            )
        )
        if existing is not None:
            raise _invoice_conflict(existing) from exc
        raise


async def _validate_catalog_items(
    session: AsyncSession,
    lines: list[InvoiceLineCreate],
) -> None:
    """Ensure referenced catalog items are visible in the current tenant."""

    for line in lines:
        catalog_item_id = getattr(line, "catalog_item_id", None)
        if catalog_item_id is None:
            continue
        catalog_item = await session.scalar(
            select(CatalogItem.id).where(CatalogItem.id == catalog_item_id)
        )
        if catalog_item is None:
            raise NotFound(f"Catalog item {catalog_item_id} was not found")


@router.post("", response_model=InvoiceOut, status_code=201)
async def create_invoice(
    payload: InvoiceCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Invoice:
    """Create an invoice with inline lines and record the mutation."""

    supplier = await session.scalar(select(Supplier).where(Supplier.id == payload.supplier_id))
    if supplier is None:
        raise NotFound(f"Supplier {payload.supplier_id} was not found")
    if payload.paid_at is not None and payload.paid_at < payload.issued_at:
        raise ValidationFailed("paid_at cannot be earlier than issued_at")
    await _validate_catalog_items(session, payload.lines)

    invoice = Invoice.new(
        tenant_id=principal.tenant_id,
        supplier_id=supplier.id,
        invoice_number=payload.invoice_number,
        issued_at=payload.issued_at,
        currency=payload.currency,
        document_id=payload.document_id,
    )
    invoice.paid_at = payload.paid_at
    default_site_id = None
    if any(line.site_id is None for line in payload.lines):
        default_site_id = (await default_site(session, principal.tenant_id)).id
    invoice.lines = [
        InvoiceLine.new(
            tenant_id=principal.tenant_id,
            invoice_id=invoice.id,
            line_no=line.line_no,
            catalog_item_id=line.catalog_item_id,
            description=line.description,
            quantity=line.quantity,
            unit=line.unit,
            unit_price=line.unit_price,
            line_type=line.line_type,
            tax_included=line.tax_included,
            tax_rate=line.tax_rate,
            site_id=line.site_id if line.site_id is not None else default_site_id,
        )
        for line in payload.lines
    ]
    await _insert_invoice(session, invoice)
    await audit(
        session,
        action="invoice.create",
        entity_type="invoice",
        entity_id=invoice.id,
        after=cast("dict[str, object]", snapshot(invoice)),
        actor=principal,
    )
    await session.flush()
    # Postgres pads numeric(18,6)/(7,4) columns to their declared scale; refresh
    # from the DB so the response reflects the stored precision, not the raw
    # input Decimal.
    await session.refresh(invoice)
    for line in invoice.lines:
        await session.refresh(line)
    return invoice


def _invoice_filters(
    *,
    supplier_id: UUID | None,
    since: date | None,
    until: date | None,
    paid: bool | None,
) -> list[ColumnElement[bool]]:
    """Build filters for the invoice list without accepting tenant input."""

    filters: list[ColumnElement[bool]] = []
    if supplier_id is not None:
        filters.append(Invoice.supplier_id == supplier_id)
    if since is not None:
        filters.append(Invoice.issued_at >= since)
    if until is not None:
        filters.append(Invoice.issued_at <= until)
    if paid is True:
        filters.append(Invoice.paid_at.is_not(None))
    elif paid is False:
        filters.append(Invoice.paid_at.is_(None))
    return filters


@router.get("", response_model=InvoicePage)
async def list_invoices(  # noqa: PLR0913, PLR0917 -- list exposes all issue filters
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    supplier_id: Annotated[UUID | None, Query()] = None,
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
    paid: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
) -> InvoicePage:
    """List tenant-visible invoices ordered newest first."""

    filters = _invoice_filters(
        supplier_id=supplier_id,
        since=since,
        until=until,
        paid=paid,
    )
    total_query = select(func.count(Invoice.id))
    invoices_query = (
        select(Invoice)
        .options(selectinload(Invoice.lines))
        .order_by(Invoice.issued_at.desc(), Invoice.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if filters:
        total_query = total_query.where(*filters)
        invoices_query = invoices_query.where(*filters)
    total = int(await session.scalar(total_query) or 0)
    invoices = list((await session.scalars(invoices_query)).all())
    return InvoicePage(
        items=[InvoiceOut.model_validate(invoice) for invoice in invoices],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{invoice_id}", response_model=InvoiceOut)
async def get_invoice(
    invoice_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Invoice:
    """Return one invoice with its lines."""

    return await _invoice_or_404(session, invoice_id)


@router.patch("/{invoice_id}", response_model=InvoiceOut)
async def patch_invoice(
    invoice_id: UUID,
    payload: InvoicePatch,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Invoice:
    """Set the payment date and audit the payment mutation."""

    invoice = await _invoice_or_404(session, invoice_id)
    if "paid_at" not in payload.model_fields_set:
        return invoice
    if payload.paid_at is not None and payload.paid_at < invoice.issued_at:
        raise ValidationFailed("paid_at cannot be earlier than issued_at")

    before = snapshot(invoice)
    invoice.paid_at = payload.paid_at
    await session.flush()
    await session.refresh(invoice)
    await audit(
        session,
        action="invoice.paid",
        entity_type="invoice",
        entity_id=invoice.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(invoice)),
        actor=principal,
    )
    await session.flush()
    return invoice


__all__ = ["router"]
