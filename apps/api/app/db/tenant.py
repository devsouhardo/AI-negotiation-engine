"""The one way to run tenant-scoped queries.

``with_tenant`` opens an explicit transaction and sets ``app.tenant_id`` for
that transaction only, which is what every row-level-security policy reads.
Transaction scope is the only safe scope under pgbouncer transaction pooling:
a session-level ``SET`` would still be set when the next client is handed the
same server connection.  ``set_config(..., is_local => true)`` is ``SET LOCAL``
in a form that takes a bind parameter, so the tenant id never reaches Postgres
as interpolated SQL.

Migrations and the seed script run before any tenant context exists and set
``ALLOW_UNSCOPED=1`` to bypass the guard in ``app.db.guard``.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, current_principal
from app.db.guard import current_tenant_id
from app.db.session import get_session
from app.logging import bind_tenant

__all__ = ["TenantMismatch", "current_tenant_id", "tenant_session", "with_tenant"]

_SET_TENANT = text("SELECT set_config('app.tenant_id', :tenant_id, true)")


class TenantMismatch(RuntimeError):  # noqa: N818 -- names come from issue 015
    """A nested ``with_tenant`` asked for a different tenant than the open block."""


@asynccontextmanager
async def with_tenant(session: AsyncSession, tenant_id: UUID) -> AsyncIterator[AsyncSession]:
    """Run the block in one transaction with ``app.tenant_id`` set to ``tenant_id``."""

    open_tenant = current_tenant_id.get()
    if open_tenant is not None:
        if open_tenant != tenant_id:
            raise TenantMismatch(f"tenant {tenant_id} requested inside an open {open_tenant} block")
        # Same tenant: reuse the outer transaction and the SET LOCAL it already made.
        yield session
        return

    # Set before the transaction opens and reset after it closes: the flush that
    # session.begin() runs on the way out is itself a tenant-table statement, and
    # the guard has to still see the context when it happens.
    token = current_tenant_id.set(tenant_id)
    try:
        async with session.begin():
            await session.execute(_SET_TENANT, {"tenant_id": str(tenant_id)})
            # RequestIdMiddleware clears the log context at the end of each request.
            bind_tenant(str(tenant_id))
            yield session
    finally:
        current_tenant_id.reset(token)


async def tenant_session(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: the request's session, scoped to the principal's tenant."""

    async with with_tenant(session, principal.tenant_id) as scoped:
        yield scoped
