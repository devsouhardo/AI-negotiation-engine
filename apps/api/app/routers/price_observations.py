"""Tenant-scoped price-observation endpoints."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import Conflict, NotFound, ValidationFailed
from app.models.item import CanonicalItem, ItemPack
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.supplier import Supplier
from app.schemas.base import QueryDatetime
from app.schemas.price_observation import (
    PriceObservationCreate,
    PriceObservationOut,
    PriceObservationPage,
)
from app.services.audit import audit, snapshot
from app.services.sites import default_site

router = APIRouter(prefix="/price-observations", tags=["price-observations"])


def _observation_conflict(existing: PriceObservation) -> Conflict:
    return Conflict(
        f"Price observation already exists with id {existing.id}",
        type="observation_exists",
        title="Price observation already exists",
    )


def _unknown_reference(reference: str) -> ValidationFailed:
    return ValidationFailed(
        f"Unknown {reference} reference",
        type="unknown_reference",
        title="Unknown reference",
    )


async def _observation_or_404(session: AsyncSession, observation_id: UUID) -> PriceObservation:
    observation = await session.scalar(
        select(PriceObservation).where(PriceObservation.id == observation_id)
    )
    if observation is None:
        raise NotFound(f"Price observation {observation_id} was not found")
    return observation


async def _insert_observation(
    session: AsyncSession,
    observation: PriceObservation,
) -> None:
    existing = await session.scalar(
        select(PriceObservation).where(
            PriceObservation.source_type == observation.source_type,
            PriceObservation.source_id == observation.source_id,
        )
    )
    if existing is not None:
        raise _observation_conflict(existing)
    try:
        async with session.begin_nested():
            session.add(observation)
            await session.flush()
    except IntegrityError as exc:
        existing = await session.scalar(
            select(PriceObservation).where(
                PriceObservation.source_type == observation.source_type,
                PriceObservation.source_id == observation.source_id,
            )
        )
        if existing is not None:
            raise _observation_conflict(existing) from exc
        raise


@router.post("", response_model=PriceObservationOut, status_code=201)
async def create_observation(
    payload: PriceObservationCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> PriceObservation:
    """Record one source price and audit the immutable fact."""

    if (
        await session.scalar(
            select(CanonicalItem.id).where(CanonicalItem.id == payload.canonical_item_id)
        )
        is None
    ):
        raise _unknown_reference("canonical_item")
    if await session.scalar(select(Supplier.id).where(Supplier.id == payload.supplier_id)) is None:
        raise _unknown_reference("supplier")
    if payload.item_pack_id is not None:
        pack = await session.scalar(select(ItemPack).where(ItemPack.id == payload.item_pack_id))
        if pack is None or pack.canonical_item_id != payload.canonical_item_id:
            raise _unknown_reference("item_pack")

    site_id = payload.site_id
    if site_id is None:
        site_id = (await default_site(session, principal.tenant_id)).id

    observation = PriceObservation.new(
        tenant_id=principal.tenant_id,
        canonical_item_id=payload.canonical_item_id,
        supplier_id=payload.supplier_id,
        source_type=payload.source_type,
        source_id=payload.source_id,
        observed_at=payload.observed_at,
        quoted_price=payload.quoted_price,
        quoted_unit=payload.quoted_unit,
        item_pack_id=payload.item_pack_id,
        quantity=payload.quantity,
        currency=payload.currency,
        tax_included=payload.tax_included,
        tax_rate=payload.tax_rate,
        freight_amount=payload.freight_amount,
        incoterm=payload.incoterm,
        payment_terms=payload.payment_terms,
        site_id=site_id,
    )
    await _insert_observation(session, observation)
    await session.refresh(observation)
    await audit(
        session,
        action="price_observation.create",
        entity_type="price_observation",
        entity_id=observation.id,
        after=cast("dict[str, object]", snapshot(observation)),
        actor=principal,
    )
    await session.flush()
    return observation


@router.get("", response_model=PriceObservationPage)
async def list_observations(  # noqa: PLR0913, PLR0917 -- filters are the public query contract
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    canonical_item_id: Annotated[UUID | None, Query()] = None,
    supplier_id: Annotated[UUID | None, Query()] = None,
    source_type: Annotated[SourceType | None, Query()] = None,
    since: Annotated[QueryDatetime | None, Query()] = None,
    until: Annotated[QueryDatetime | None, Query()] = None,
    normalization_status: Annotated[NormalizationStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
) -> PriceObservationPage:
    """List observations with deterministic newest-first ordering."""

    filters: list[ColumnElement[bool]] = []
    if canonical_item_id is not None:
        filters.append(PriceObservation.canonical_item_id == canonical_item_id)
    if supplier_id is not None:
        filters.append(PriceObservation.supplier_id == supplier_id)
    if source_type is not None:
        filters.append(PriceObservation.source_type == source_type)
    if since is not None:
        filters.append(PriceObservation.observed_at >= since)
    if until is not None:
        filters.append(PriceObservation.observed_at <= until)
    if normalization_status is not None:
        filters.append(PriceObservation.normalization_status == normalization_status)

    total = int(await session.scalar(select(func.count(PriceObservation.id)).where(*filters)) or 0)
    observations = (
        await session.scalars(
            select(PriceObservation)
            .where(*filters)
            .order_by(PriceObservation.observed_at.desc(), PriceObservation.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return PriceObservationPage(
        items=[PriceObservationOut.model_validate(observation) for observation in observations],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{observation_id}", response_model=PriceObservationOut)
async def get_observation(
    observation_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> PriceObservation:
    """Return one tenant-visible price observation."""

    return await _observation_or_404(session, observation_id)


__all__ = ["router"]
