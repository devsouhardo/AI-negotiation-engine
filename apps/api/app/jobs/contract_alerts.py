"""Daily deterministic contract renewal and expiry alerts as review items."""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.db.tenant import with_tenant
from app.jobs.registry import job
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.review import ReviewItem
from app.models.tenant import Tenant
from app.rules.contract_dates import Alert, alerts_for
from app.services.audit import audit
from app.services.review import route_to_review


def _renewal_constraint_for(
    alert: Alert, constraints: list[ContractConstraint], expires_at: date
) -> ContractConstraint | None:
    """Find the constraint whose notice deadline produced this alert."""

    for constraint in constraints:
        notice_days = constraint.value.get("notice_days")
        if not isinstance(notice_days, int):
            continue
        if expires_at - timedelta(days=notice_days) == alert.deadline:
            return constraint
    return None


def _reason_and_audience(
    alert: Alert, expires_at: date, constraints: list[ContractConstraint]
) -> tuple[str, str]:
    expires = expires_at.isoformat()
    if alert.kind == "contract_expiry":
        return f"contract expires {expires} ({alert.days_left} days)", "buyer"

    if alert.missed:
        constraint = _renewal_constraint_for(alert, constraints, expires_at)
        auto = bool(constraint.value.get("auto")) if constraint is not None else False
        verb = "auto-renews" if auto else "expires"
        return f"notice deadline {alert.deadline.isoformat()} missed, {verb} {expires}", "admin"

    return (
        f"renewal notice due {alert.deadline.isoformat()} ({alert.days_left} days), "
        f"term ends {expires}",
        "buyer",
    )


async def _process_contract(session: AsyncSession, contract: Contract, today: date) -> None:
    expires_at = contract.expires_at
    if expires_at is None:
        return
    constraints = [c for c in contract.constraints if c.kind == ConstraintKind.RENEWAL.value]
    for alert in alerts_for(contract, constraints, today):
        dedupe_key = f"{alert.kind}:{contract.id}:{expires_at.isoformat()}"
        existing = await session.scalar(
            select(ReviewItem.id).where(
                ReviewItem.tenant_id == contract.tenant_id,
                ReviewItem.dedupe_key == dedupe_key,
            )
        )
        if existing is not None:
            continue

        reason, audience = _reason_and_audience(alert, expires_at, constraints)
        item = await route_to_review(
            session,
            kind=alert.kind,
            subject_type="contract",
            subject_id=contract.id,
            reason=reason,
            dedupe_key=dedupe_key,
            audience=audience,
        )
        await audit(
            session,
            action="contract.alert_raised",
            entity_type="review_item",
            entity_id=item.id,
            after={"kind": alert.kind, "reason": reason, "audience": audience},
        )
        await session.flush()


async def _process_tenant(session: AsyncSession, tenant_id: UUID, today: date) -> None:
    contracts = list(
        (
            await session.scalars(
                select(Contract).where(
                    Contract.tenant_id == tenant_id, Contract.expires_at.is_not(None)
                )
            )
        ).all()
    )
    for contract in contracts:
        await _process_contract(session, contract, today)


def _today(payload: dict[str, object]) -> date:
    raw = payload.get("today")
    if isinstance(raw, str):
        return date.fromisoformat(raw)
    return datetime.now(UTC).date()


@job("contract_alerts")
async def contract_alerts(session: AsyncSession, payload: dict[str, object]) -> None:
    """Raise renewal and expiry review items for every tenant's contracts."""

    today = _today(payload)
    scoped_tenant = current_tenant_id.get()
    if scoped_tenant is not None:
        await _process_tenant(session, scoped_tenant, today)
        return

    tenant_ids = list((await session.scalars(select(Tenant.id).order_by(Tenant.id))).all())
    # The tenant lookup autobegins a transaction; with_tenant owns the
    # transaction for each individual tenant and therefore needs a clean
    # session before the first fan-out block.
    await session.commit()
    for tenant_id in tenant_ids:
        async with with_tenant(session, tenant_id):
            await _process_tenant(session, tenant_id, today)


__all__ = ["contract_alerts"]
