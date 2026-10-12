"""Tenant-scoped supplier and supplier-contact endpoints."""

from datetime import UTC, date, datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import ColumnElement, func, or_, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.permissions import Permission, has
from app.auth.principal import Principal, current_principal
from app.db.like import LIKE_ESCAPE, contains_pattern
from app.db.tenant import tenant_session
from app.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.models.supplier import Supplier, SupplierContact
from app.rules.names import normalize_supplier_name
from app.schemas.supplier import (
    ContactCreate,
    ContactOut,
    Page,
    SupplierCreate,
    SupplierList,
    SupplierOut,
    SupplierPatch,
    SupplierPrice,
)
from app.services.audit import audit, snapshot
from app.services.supplier_prices import supplier_prices
from app.services.supplier_profile import SupplierProfile, overview, profile

router = APIRouter(prefix="/suppliers", tags=["suppliers"])


def _supplier_search_filter(q: str) -> ColumnElement[bool]:
    pattern = contains_pattern(q)
    if pattern is None:
        return true()
    contact_match = select(SupplierContact.id).where(
        SupplierContact.supplier_id == Supplier.id,
        SupplierContact.email.ilike(pattern, escape=LIKE_ESCAPE),
    )
    return or_(Supplier.name.ilike(pattern, escape=LIKE_ESCAPE), contact_match.exists())


async def _supplier_or_404(session: AsyncSession, supplier_id: UUID) -> Supplier:
    supplier = await session.scalar(
        select(Supplier).options(selectinload(Supplier.contacts)).where(Supplier.id == supplier_id)
    )
    if supplier is None:
        raise NotFound(f"Supplier {supplier_id} was not found")
    return supplier


def _supplier_conflict(existing: Supplier) -> Conflict:
    return Conflict(
        f"Supplier already exists with id {existing.id}",
        type="supplier_exists",
        title="Supplier already exists",
    )


def _contact_conflict(existing: SupplierContact) -> Conflict:
    return Conflict(
        f"Supplier contact already exists with id {existing.id}",
        type="contact_exists",
        title="Supplier contact already exists",
    )


async def _insert_supplier(
    session: AsyncSession,
    supplier: Supplier,
) -> None:
    """Insert a supplier while retaining a useful duplicate conflict."""

    existing = await session.scalar(
        select(Supplier).where(Supplier.normalized_name == supplier.normalized_name)
    )
    if existing is not None:
        raise _supplier_conflict(existing)
    try:
        async with session.begin_nested():
            session.add(supplier)
            await session.flush()
    except IntegrityError as exc:
        existing = await session.scalar(
            select(Supplier).where(Supplier.normalized_name == supplier.normalized_name)
        )
        if existing is not None:
            raise _supplier_conflict(existing) from exc
        raise


async def _insert_contact(
    session: AsyncSession,
    contact: SupplierContact,
) -> None:
    """Insert a contact while retaining a useful duplicate conflict."""

    existing = await session.scalar(
        select(SupplierContact).where(
            SupplierContact.supplier_id == contact.supplier_id,
            SupplierContact.email == contact.email,
        )
    )
    if existing is not None:
        raise _contact_conflict(existing)
    try:
        async with session.begin_nested():
            session.add(contact)
            await session.flush()
    except IntegrityError as exc:
        existing = await session.scalar(
            select(SupplierContact).where(
                SupplierContact.supplier_id == contact.supplier_id,
                SupplierContact.email == contact.email,
            )
        )
        if existing is not None:
            raise _contact_conflict(existing) from exc
        raise


@router.get("", response_model=Page[SupplierOut])
async def list_suppliers(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    q: str = Query(default="", pattern=r"^[^\x00]*$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=9_223_372_036_854_775_807),
) -> Page[SupplierOut]:
    """List suppliers ordered by name, optionally matching a contact email."""

    search_filter = _supplier_search_filter(q)
    total = await session.scalar(select(func.count(Supplier.id)).where(search_filter)) or 0
    suppliers = (
        await session.scalars(
            select(Supplier)
            .options(selectinload(Supplier.contacts))
            .where(search_filter)
            .order_by(Supplier.name, Supplier.id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return Page[SupplierOut](
        items=[SupplierOut.model_validate(supplier) for supplier in suppliers],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=SupplierOut, status_code=201)
async def create_supplier(
    payload: SupplierCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Supplier:
    """Create a supplier and record the mutation in the audit log."""

    # Citing a supplier is an admin decision on create too, not only on PATCH (#596).
    if not payload.do_not_cite and not has(principal, Permission.SUPPLIER_DO_NOT_CITE_WRITE):
        raise Forbidden("requires supplier.do_not_cite.write")
    normalized_name = normalize_supplier_name(payload.name)
    if not normalized_name:
        raise ValidationFailed("name must contain at least one letter or number")
    supplier = Supplier.new(
        tenant_id=principal.tenant_id,
        name=payload.name,
        normalized_name=normalized_name,
        do_not_cite=payload.do_not_cite,
        notes=payload.notes,
    )
    await _insert_supplier(session, supplier)
    await session.refresh(supplier)
    await audit(
        session,
        action="supplier.create",
        entity_type="supplier",
        entity_id=supplier.id,
        after=cast("dict[str, object]", snapshot(supplier)),
        actor=principal,
    )
    await session.flush()
    return supplier


# Declared before /suppliers/{supplier_id}, which would otherwise read "overview" as an id.
@router.get("/overview", response_model=SupplierList)
async def list_supplier_overview(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    as_of: date | None = None,
) -> SupplierList:
    """Every supplier with its 12-month spend, items and contract, biggest spend first.

    ``below_minimum`` compares the score with the policy minimum, so the list's filters
    and colors never decide a threshold in the browser.
    """

    return await overview(session, as_of if as_of is not None else datetime.now(UTC).date())


@router.get("/{supplier_id}/prices", response_model=list[SupplierPrice])
async def list_supplier_prices(
    supplier_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> list[SupplierPrice]:
    """Each item this supplier priced, with its latest price as quoted and per base unit.

    The per-unit price is the stored normalized value, or null with the reasons it is not
    comparable yet (an unconfirmed pack carries the pack id to confirm).
    """

    return await supplier_prices(session, supplier_id)


@router.get("/{supplier_id}", response_model=SupplierOut)
async def get_supplier(
    supplier_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Supplier:
    """Return a supplier and its tenant-visible contacts."""

    return await _supplier_or_404(session, supplier_id)


@router.get("/{supplier_id}/profile", response_model=SupplierProfile)
async def get_supplier_profile(
    supplier_id: UUID,
    session: Annotated[AsyncSession, Depends(tenant_session)],
    as_of: date | None = None,
) -> SupplierProfile:
    """Return deterministic spend and relationship aggregates for a supplier."""

    effective_as_of = as_of if as_of is not None else datetime.now(UTC).date()
    return await profile(session, supplier_id, effective_as_of)


@router.patch("/{supplier_id}", response_model=SupplierOut)
async def patch_supplier(
    supplier_id: UUID,
    payload: SupplierPatch,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Supplier:
    """Update editable supplier fields and record before/after snapshots."""

    supplier = await _supplier_or_404(session, supplier_id)
    if "do_not_cite" in payload.model_fields_set and not has(
        principal, Permission.SUPPLIER_DO_NOT_CITE_WRITE
    ):
        raise Forbidden("requires supplier.do_not_cite.write")
    before = snapshot(supplier)
    if "name" in payload.model_fields_set and payload.name is not None:
        normalized_name = normalize_supplier_name(payload.name)
        if not normalized_name:
            raise ValidationFailed("name must contain at least one letter or number")
        existing = await session.scalar(
            select(Supplier).where(
                Supplier.normalized_name == normalized_name,
                Supplier.id != supplier.id,
            )
        )
        if existing is not None:
            raise _supplier_conflict(existing)
        supplier.name = payload.name
        supplier.normalized_name = normalized_name
    if "notes" in payload.model_fields_set:
        supplier.notes = payload.notes
    if "do_not_cite" in payload.model_fields_set and payload.do_not_cite is not None:
        supplier.do_not_cite = payload.do_not_cite
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        existing = await session.scalar(
            select(Supplier).where(
                Supplier.normalized_name == supplier.normalized_name,
                Supplier.id != supplier.id,
            )
        )
        if existing is not None:
            raise _supplier_conflict(existing) from exc
        raise
    await session.refresh(supplier)
    await audit(
        session,
        action="supplier.update",
        entity_type="supplier",
        entity_id=supplier.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(supplier)),
        actor=principal,
    )
    await session.flush()
    return supplier


@router.post("/{supplier_id}/contacts", response_model=ContactOut, status_code=201)
async def create_contact(
    supplier_id: UUID,
    payload: ContactCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> SupplierContact:
    """Create a normalized supplier contact and audit the mutation."""

    supplier = await _supplier_or_404(session, supplier_id)
    contact = SupplierContact.new(
        tenant_id=supplier.tenant_id,
        supplier_id=supplier.id,
        email=payload.email,
        name=payload.name,
        source=payload.source,
    )
    await _insert_contact(session, contact)
    await session.refresh(contact)
    await audit(
        session,
        action="supplier_contact.create",
        entity_type="supplier_contact",
        entity_id=contact.id,
        after=cast("dict[str, object]", snapshot(contact)),
        actor=principal,
    )
    await session.flush()
    return contact


@router.get("/{supplier_id}/contacts", response_model=list[ContactOut])
async def list_contacts(
    supplier_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> list[SupplierContact]:
    """Return contacts belonging to a tenant-visible supplier."""

    await _supplier_or_404(session, supplier_id)
    return list(
        (
            await session.scalars(
                select(SupplierContact)
                .where(SupplierContact.supplier_id == supplier_id)
                .order_by(SupplierContact.email)
            )
        ).all()
    )


__all__ = ["router"]
