"""Nightly deterministic supplier-score recomputation."""

from collections.abc import Mapping
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import uuid7
from app.db.guard import current_tenant_id
from app.db.tenant import with_tenant
from app.jobs.registry import job
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.rules.supplier_score import DEFAULT_WEIGHTS, ScoreResult, Weights, score
from app.services.audit import audit
from app.services.supplier_score import gather_inputs, supplier_score_history

_DEFAULT_COMPONENTS = {
    "price": 40,
    "accuracy": 25,
    "responsiveness": 20,
    "compliance": 15,
}


async def _tenant_weights(session: AsyncSession, tenant_id: UUID) -> Weights:
    """Read tenant-visible weights, tolerating pre-score settings rows."""

    raw = await session.scalar(
        text("SELECT score_weights FROM tenant_settings WHERE tenant_id = :tenant_id"),
        {"tenant_id": tenant_id},
    )
    if not isinstance(raw, Mapping):
        return DEFAULT_WEIGHTS
    values = dict(raw)
    return Weights(
        price=values.get("price", _DEFAULT_COMPONENTS["price"]),
        accuracy=values.get("accuracy", _DEFAULT_COMPONENTS["accuracy"]),
        responsiveness=values.get("responsiveness", _DEFAULT_COMPONENTS["responsiveness"]),
        compliance=values.get("compliance", _DEFAULT_COMPONENTS["compliance"]),
    )


def _score_value(result: ScoreResult) -> Decimal | None:
    return None if result.score is None else Decimal(result.score)


async def _score_tenant(session: AsyncSession, tenant_id: UUID) -> None:
    weights = await _tenant_weights(session, tenant_id)
    suppliers = list((await session.scalars(select(Supplier).order_by(Supplier.id))).all())
    for supplier in suppliers:
        inputs = await gather_inputs(session, supplier.id)
        result = score(inputs, weights)
        new_score = _score_value(result)
        old_score = supplier.score
        if old_score == new_score:
            continue

        supplier.score = new_score
        await session.flush()
        await session.execute(
            supplier_score_history.insert().values(
                id=uuid7(),
                tenant_id=tenant_id,
                supplier_id=supplier.id,
                scored_at=func.now(),
                score=new_score,
                components=result.components,
            )
        )
        await audit(
            session,
            action="supplier.scored",
            entity_type="supplier",
            entity_id=supplier.id,
            before={"score": None if old_score is None else str(old_score)},
            after={
                "score": None if new_score is None else str(new_score),
                "components": result.components,
            },
        )


@job("supplier_score")
async def supplier_score(session: AsyncSession, payload: dict[str, object]) -> None:
    """Recompute every tenant, or the tenant selected by a fan-out job."""

    del payload
    scoped_tenant = current_tenant_id.get()
    if scoped_tenant is not None:
        await _score_tenant(session, scoped_tenant)
        return

    # The cron registry currently emits this job globally. Keep the handler
    # tenant-safe while supporting a later tenant_fanout=True registry flag.
    tenant_ids = list((await session.scalars(select(Tenant.id).order_by(Tenant.id))).all())
    # The tenant lookup autobegins a transaction; with_tenant owns the
    # transaction for each individual tenant and therefore needs a clean
    # session before the first fan-out block.
    await session.commit()
    for tenant_id in tenant_ids:
        async with with_tenant(session, tenant_id):
            await _score_tenant(session, tenant_id)


__all__ = ["supplier_score"]
