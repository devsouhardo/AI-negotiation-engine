"""Delete a tenant only after a recent completed export exists."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import Base
from app.db.guard import current_tenant_id, exempt_tenant_tables, tenant_tables
from app.db.tenant import with_tenant
from app.integrations.storage import Storage
from app.jobs.registry import job
from app.jobs.tenant_export import _storage_from_settings
from app.models.tenant import Membership, Tenant
from app.models.tenant_export import TenantDeletionLog, TenantExport

EXPORT_FRESHNESS = timedelta(hours=24)


def _delete_storage_objects(storage: Storage, prefix: str) -> int:
    """Delete every object currently listed under a tenant prefix."""

    keys = list(storage.list_prefix(prefix))
    for key in keys:
        storage.delete(key)
    return len(keys)


async def _run_delete(
    session: AsyncSession,
    tenant_id: UUID,
    actor_id: UUID | None,
    confirmation: str | None,
) -> None:
    fresh_after = datetime.now(UTC) - EXPORT_FRESHNESS
    export = await session.scalar(
        select(TenantExport)
        .where(
            TenantExport.tenant_id == tenant_id,
            TenantExport.status == "completed",
            TenantExport.storage_key.is_not(None),
            TenantExport.created_at >= fresh_after,
        )
        .order_by(TenantExport.created_at.desc())
        .limit(1)
    )
    if export is None:
        raise ValueError("a completed export from the last 24 hours is required")

    tenant = await session.scalar(select(Tenant).where(Tenant.id == tenant_id))
    if tenant is None:
        return
    tenant_slug = tenant.slug
    if confirmation is not None and confirmation != tenant_slug:
        raise ValueError("tenant deletion confirmation does not match tenant slug")

    storage = _storage_from_settings()
    object_count = await asyncio.to_thread(
        _delete_storage_objects,
        storage,
        f"tenants/{tenant_id}/",
    )

    row_counts: dict[str, int] = {}
    tenant_table_names = set(tenant_tables() - exempt_tenant_tables())
    tenant_table_names.discard("membership")
    tenant_table_names.discard("job")
    # audit_log and price_observation are append-only: migration 0191 revoked
    # DELETE (and UPDATE, for audit_log) on both from apron_app, the runtime
    # role this job runs as, so the audit trail and price history stay
    # immutable even to a compromised or buggy app process. Tenant deletion
    # leaves their rows in place, orphaned under the deleted tenant_id, rather
    # than widening that grant for one admin operation. Full erasure of these
    # two tables is a manual, out-of-band operator step.
    tenant_table_names.discard("audit_log")
    tenant_table_names.discard("price_observation")

    # sorted_tables orders parents before children; reverse it so foreign-key
    # children are removed before their referenced rows.
    for table in reversed(Base.metadata.sorted_tables):
        if table.name not in tenant_table_names:
            continue
        result = await session.execute(delete(table).where(table.c.tenant_id == tenant_id))
        row_counts[table.name] = int(getattr(result, "rowcount", 0) or 0)

    membership_result = await session.execute(
        delete(Membership).where(Membership.tenant_id == tenant_id)
    )
    row_counts["membership"] = int(getattr(membership_result, "rowcount", 0) or 0)

    tenant_result = await session.execute(delete(Tenant).where(Tenant.id == tenant_id))
    row_counts["tenant"] = int(getattr(tenant_result, "rowcount", 0) or 0)
    deletion_log = TenantDeletionLog.new(
        tenant_slug=tenant_slug,
        row_counts=row_counts,
        object_count=object_count,
        actor_id=actor_id,
    )
    session.add(deletion_log)
    await session.flush()


@job("tenant_delete")
async def tenant_delete(session: AsyncSession, payload: dict[str, object]) -> None:
    """Delete one tenant and retain a global deletion record."""

    raw_tenant_id = payload.get("tenant_id")
    if not isinstance(raw_tenant_id, str):
        raise ValueError("tenant deletion payload has no tenant_id")
    tenant_id = UUID(raw_tenant_id)
    raw_actor_id = payload.get("actor_id")
    actor_id = UUID(raw_actor_id) if isinstance(raw_actor_id, str) else None
    confirmation = payload.get("confirm")
    if confirmation is not None and not isinstance(confirmation, str):
        raise ValueError("tenant deletion confirmation is invalid")
    open_tenant = current_tenant_id.get()
    if open_tenant is not None and open_tenant != tenant_id:
        raise ValueError("tenant deletion tenant does not match open tenant context")
    if open_tenant is None:
        async with with_tenant(session, tenant_id):
            await _run_delete(session, tenant_id, actor_id, confirmation)
    else:
        await _run_delete(session, tenant_id, actor_id, confirmation)


__all__ = ["EXPORT_FRESHNESS", "tenant_delete"]
