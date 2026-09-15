"""Load observations from the database and hand them to the pure baseline rule."""

import logging
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.models.invoice import Invoice, InvoiceLine
from app.models.price_observation import PriceObservation
from app.models.tenant_settings import TenantSettings
from app.rules.baseline import Baseline, NoBaseline, ObservationView
from app.rules.baseline import select as select_baseline

logger = logging.getLogger(__name__)


async def for_item(
    session: AsyncSession,
    canonical_item_id: UUID,
    site_id: UUID | None,
    as_of: date,
    item_pack_id: UUID | None = None,
) -> Baseline | NoBaseline:
    """Pick the baseline for one canonical item from its stored observations."""

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("baseline selection requires tenant context")

    tenant_settings = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    single_site = tenant_settings is None or tenant_settings.single_site
    effective_site_id = None if single_site else site_id

    rows = (
        await session.execute(
            select(PriceObservation, Invoice.paid_at)
            .outerjoin(InvoiceLine, InvoiceLine.id == PriceObservation.source_id)
            .outerjoin(Invoice, Invoice.id == InvoiceLine.invoice_id)
            .where(
                PriceObservation.tenant_id == tenant_id,
                PriceObservation.canonical_item_id == canonical_item_id,
            )
        )
    ).all()

    observations = [
        ObservationView(
            id=observation.id,
            source_type=observation.source_type,
            observed_at=observation.observed_at.date(),
            paid=paid_at is not None,
            site_id=observation.site_id,
            item_pack_id=observation.item_pack_id,
            normalized_unit_price=observation.normalized_unit_price,
            normalization_status=observation.normalization_status,
            currency=observation.currency,
        )
        for observation, paid_at in rows
    ]

    result = select_baseline(
        observations,
        site_id=effective_site_id,
        as_of=as_of,
        item_pack_id=item_pack_id,
    )
    if isinstance(result, Baseline):
        logger.debug("baseline selected observation_id=%s", result.observation_id)
    return result


__all__ = ["for_item"]
