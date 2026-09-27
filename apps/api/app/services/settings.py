"""Tenant settings persistence and the ingestion region lock contract.

The document finalize step (#190) and inbound email endpoint (#217) call
``lock_region`` after their first successful ingestion.  The lock is a flag on
``tenant_settings`` because the document table does not exist yet.
"""

from typing import cast
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.errors import AppError
from app.models.tenant_settings import DEFAULT_WON_DEFINITION, TenantSettings
from app.rules.autonomy import validate_level
from app.schemas.settings import TenantSettingsUpdate
from app.services import platform_flags
from app.services.audit import audit, snapshot
from app.services.sites import default_site


async def get_or_create_settings(session: AsyncSession, tenant_id: UUID) -> TenantSettings:
    """Insert defaults once, then return the tenant's settings row."""

    statement = (
        insert(TenantSettings)
        .values(
            id=TenantSettings.new(tenant_id).id,
            tenant_id=tenant_id,
            base_currency="USD",
            region="us",
            timezone="UTC",
            retention_days=365,
            tax_default="unknown",
            digest_enabled=True,
            autonomy_level=1,
            won_definition=DEFAULT_WON_DEFINITION,
            single_site=True,
            compare_across_sites=False,
            checklist={},
        )
        .on_conflict_do_nothing(index_elements=[TenantSettings.tenant_id])
    )
    await session.execute(statement)
    settings = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    if settings is None:
        raise RuntimeError("tenant settings row could not be created or selected")
    await default_site(session, tenant_id)
    return settings


async def _check_autonomy_level(session: AsyncSession, requested: int | None, current: int) -> None:
    """Refuse a level the ladder does not allow yet (#260): 3 needs the
    ``GATES_PASSED`` platform flag, 4 is never available in this release."""

    if requested is None or requested == current:
        return
    gates = await platform_flags.gates_passed(session)
    reason = validate_level(requested, gates_passed=gates)
    if reason is not None:
        raise AppError(
            f"Autonomy level {requested} is not available ({reason})",
            status=422,
            type=reason,
            title="Autonomy level not available",
        )


def _apply_scalar_fields(settings: TenantSettings, patch: TenantSettingsUpdate) -> None:
    """Copy every simple field a patch sets onto the row; region's lock is checked by the caller."""

    if patch.base_currency is not None:
        settings.base_currency = patch.base_currency
    if patch.region is not None:
        settings.region = patch.region.value
    if patch.timezone is not None:
        settings.timezone = patch.timezone
    if patch.retention_days is not None:
        settings.retention_days = patch.retention_days
    if patch.tax_default is not None:
        settings.tax_default = patch.tax_default.value
    if patch.digest_enabled is not None:
        settings.digest_enabled = patch.digest_enabled
    if patch.autonomy_level is not None:
        settings.autonomy_level = patch.autonomy_level
    if patch.won_definition is not None:
        settings.won_definition = patch.won_definition
    if patch.single_site is not None:
        settings.single_site = patch.single_site
    if patch.compare_across_sites is not None:
        settings.compare_across_sites = patch.compare_across_sites


async def update_settings(
    session: AsyncSession,
    tenant_id: UUID,
    patch: TenantSettingsUpdate,
    actor: Principal,
) -> TenantSettings:
    """Apply an admin patch and record its before/after audit snapshots."""

    settings = await get_or_create_settings(session, tenant_id)
    if (
        patch.region is not None
        and patch.region.value != settings.region
        and settings.region_locked_at is not None
    ):
        raise AppError(
            "Region cannot change after ingestion",
            status=409,
            type="region_locked",
            title="Region cannot change after ingestion",
        )

    level_before = settings.autonomy_level
    await _check_autonomy_level(session, patch.autonomy_level, level_before)

    before = snapshot(settings)
    _apply_scalar_fields(settings, patch)
    if patch.checklist is not None:
        checklist = dict(settings.checklist)
        checklist.update({item.value: status.value for item, status in patch.checklist.items()})
        settings.checklist = checklist
    if patch.score_weights is not None:
        settings.score_weights = patch.score_weights.model_dump()

    await session.flush()
    # ``updated_at`` is a server-generated value and SQLAlchemy expires it
    # after the UPDATE. Refresh while still in the async session before taking
    # the response/audit snapshot, avoiding an implicit async lazy load.
    await session.refresh(settings)
    await audit(
        session,
        action="tenant_settings.update",
        entity_type="tenant_settings",
        entity_id=settings.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(settings)),
        actor=actor,
    )
    await _audit_level_change(session, settings, level_before, actor)
    await session.flush()
    return settings


async def _audit_level_change(
    session: AsyncSession, settings: TenantSettings, level_before: int, actor: Principal
) -> None:
    """A level change gets its own ``settings.autonomy_level`` audit row so the
    ladder's history is one query, not a diff of full settings snapshots."""

    if settings.autonomy_level == level_before:
        return
    await audit(
        session,
        action="settings.autonomy_level",
        entity_type="tenant_settings",
        entity_id=settings.id,
        before={"autonomy_level": level_before},
        after={"autonomy_level": settings.autonomy_level},
        actor=actor,
    )


async def lock_region(session: AsyncSession, tenant_id: UUID) -> None:
    """Lock the region once after ingestion; repeated calls are harmless."""

    await session.execute(
        update(TenantSettings)
        .where(
            TenantSettings.tenant_id == tenant_id,
            TenantSettings.region_locked_at.is_(None),
        )
        .values(region_locked_at=func.now())
    )


__all__ = ["get_or_create_settings", "lock_region", "update_settings"]
