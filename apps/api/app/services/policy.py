"""Negotiation policy persistence.

The row is storage and validation only: nothing here computes a floor price
or a risk tier. rules/policy.py (#249), rules/risk.py (#250), target
validation (#252) and approval routing (#255) read the row this module
returns and apply it as a check against model output, never as text fed
back into a model.
"""

from decimal import Decimal
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.models.negotiation_policy import NegotiationPolicy
from app.models.tenant_settings import TenantSettings
from app.schemas.policy import NegotiationPolicyUpdate
from app.services.audit import audit, snapshot


async def base_currency(session: AsyncSession, tenant_id: UUID) -> str:
    """The tenant's base currency: the unit ``spend_high_threshold`` is stored in."""

    currency = await session.scalar(
        select(TenantSettings.base_currency).where(TenantSettings.tenant_id == tenant_id)
    )
    return str(currency or "USD")


async def get_or_create_policy(session: AsyncSession, tenant_id: UUID) -> NegotiationPolicy:
    """Insert the defaults row once, then return the tenant's policy row."""

    statement = (
        insert(NegotiationPolicy)
        .values(
            id=NegotiationPolicy.new(tenant_id).id,
            tenant_id=tenant_id,
            max_concession_pct=Decimal("12"),
            min_supplier_score=60,
            spend_high_threshold=Decimal("25000"),
            payment_terms_max_days=60,
            allow_volume_commitments=False,
            allow_contract_changes=False,
            auto_send_low_risk=True,
            medium_requires_approval=True,
        )
        .on_conflict_do_nothing(index_elements=[NegotiationPolicy.tenant_id])
    )
    await session.execute(statement)
    policy = await session.scalar(
        select(NegotiationPolicy).where(NegotiationPolicy.tenant_id == tenant_id)
    )
    if policy is None:
        raise RuntimeError("negotiation policy row could not be created or selected")
    return policy


async def update_policy(
    session: AsyncSession,
    tenant_id: UUID,
    patch: NegotiationPolicyUpdate,
    actor: Principal,
) -> NegotiationPolicy:
    """Apply an admin patch and record its before/after audit snapshots."""

    policy = await get_or_create_policy(session, tenant_id)
    before = snapshot(policy)
    if patch.max_concession_pct is not None:
        policy.max_concession_pct = patch.max_concession_pct
    if patch.min_supplier_score is not None:
        policy.min_supplier_score = patch.min_supplier_score
    if patch.spend_high_threshold is not None:
        policy.spend_high_threshold = patch.spend_high_threshold
    if patch.payment_terms_max_days is not None:
        policy.payment_terms_max_days = patch.payment_terms_max_days
    if patch.allow_volume_commitments is not None:
        policy.allow_volume_commitments = patch.allow_volume_commitments
    if patch.allow_contract_changes is not None:
        policy.allow_contract_changes = patch.allow_contract_changes
    if patch.auto_send_low_risk is not None:
        policy.auto_send_low_risk = patch.auto_send_low_risk
    if patch.medium_requires_approval is not None:
        policy.medium_requires_approval = patch.medium_requires_approval

    await session.flush()
    # ``updated_at`` is a server-generated value and SQLAlchemy expires it
    # after the UPDATE. Refresh while still in the async session before taking
    # the response/audit snapshot, avoiding an implicit async lazy load.
    await session.refresh(policy)
    await audit(
        session,
        action="policy.update",
        entity_type="negotiation_policy",
        entity_id=policy.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(policy)),
        actor=actor,
    )
    await session.flush()
    return policy


__all__ = ["get_or_create_policy", "update_policy"]
