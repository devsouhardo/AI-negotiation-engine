"""Realization matcher job -- ``@job("realize_savings")`` (#265).

Two triggers: ``{"observation_ids": [...]}`` after normalization of invoice or
PO observations (``app/jobs/normalize.py`` enqueues it), and a nightly
``all_open`` backstop with no ``observation_ids`` -- for observations that
normalized before their savings event was agreed, or that a prior run missed.
Mirrors the tenant-fanout shape of ``app/jobs/scan_opportunities.py``.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.db.tenant import with_tenant
from app.jobs.registry import job
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.realization_link import RealizationLink
from app.models.tenant import Tenant
from app.services import realization as realization_service

_MATCHABLE_SOURCE_TYPES = (SourceType.INVOICE.value, SourceType.PO.value)


def _uuid_values(payload: dict[str, object]) -> list[UUID] | None:
    raw = payload.get("observation_ids")
    if not isinstance(raw, list):
        return None
    return [value if isinstance(value, UUID) else UUID(str(value)) for value in raw]


async def _try_realize(session: AsyncSession, observation: PriceObservation) -> None:
    event = await realization_service.match(session, observation)
    if event is not None:
        await realization_service.apply(session, event, observation)


async def _run_observations(session: AsyncSession, observation_ids: list[UUID]) -> None:
    query = select(PriceObservation).where(PriceObservation.id.in_(observation_ids))
    observations = (await session.scalars(query)).all()
    for observation in observations:
        await _try_realize(session, observation)


async def _run_backstop(session: AsyncSession, tenant_id: UUID) -> None:
    """Re-scan normalized invoice/PO observations no link has proven yet."""

    linked = select(RealizationLink.observation_id)
    observations = (
        await session.scalars(
            select(PriceObservation).where(
                PriceObservation.tenant_id == tenant_id,
                PriceObservation.source_type.in_(_MATCHABLE_SOURCE_TYPES),
                PriceObservation.normalization_status == NormalizationStatus.NORMALIZED.value,
                PriceObservation.id.not_in(linked),
            )
        )
    ).all()
    for observation in observations:
        await _try_realize(session, observation)
        await session.flush()


@job("realize_savings")
async def realize_savings(session: AsyncSession, payload: dict[str, object]) -> None:
    """Match freshly normalized observations, or run the nightly backstop."""

    observation_ids = _uuid_values(payload)
    if observation_ids is not None:
        await _run_observations(session, observation_ids)
        return

    scoped_tenant = current_tenant_id.get()
    if scoped_tenant is not None:
        await _run_backstop(session, scoped_tenant)
        return

    tenant_ids = list((await session.scalars(select(Tenant.id).order_by(Tenant.id))).all())
    # with_tenant owns the transaction for each tenant in turn; the tenant
    # lookup above autobegins one that must be closed first (mirrors
    # jobs/scan_opportunities.py).
    await session.commit()
    for tenant_id in tenant_ids:
        async with with_tenant(session, tenant_id):
            await _run_backstop(session, tenant_id)


__all__ = ["realize_savings"]
