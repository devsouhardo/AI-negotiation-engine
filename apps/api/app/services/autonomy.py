"""Apply the autonomy ladder (``app.rules.autonomy``) to one tenant (#260).

Every draft, send and reassess path calls ``require`` (raise a 409) or
``is_allowed`` (branch) here rather than reading ``autonomy_level`` itself,
so the level, the ``GATES_PASSED`` flag and the denial reason stay in one
place.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import Conflict
from app.models.tenant_settings import DEFAULT_AUTONOMY_LEVEL, TenantSettings
from app.rules.autonomy import Action, Allowed, Denied, allows
from app.services import platform_flags


async def current_level(session: AsyncSession, tenant_id: UUID) -> int:
    """The tenant's stored level, or the default the settings API would create.

    A plain read, unlike ``get_or_create_settings``: read paths such as
    ``GET /policy`` must not create rows as a side effect.
    """

    level = await session.scalar(
        select(TenantSettings.autonomy_level).where(TenantSettings.tenant_id == tenant_id)
    )
    return DEFAULT_AUTONOMY_LEVEL if level is None else level


async def decide(
    session: AsyncSession,
    tenant_id: UUID,
    action: Action,
    *,
    risk_tier: str | None = None,
    approval_status: str | None = None,
) -> Allowed | Denied:
    level = await current_level(session, tenant_id)
    gates = await platform_flags.gates_passed(session)
    return allows(
        level,
        action,
        risk_tier=risk_tier,
        approval_status=approval_status,
        gates_passed=gates,
    )


async def is_allowed(session: AsyncSession, tenant_id: UUID, action: Action) -> bool:
    return isinstance(await decide(session, tenant_id, action), Allowed)


def raise_if_denied(decision: Allowed | Denied, *, what: str) -> None:
    """Turn a ``Denied`` into the 409 every enforcement point answers with."""

    if isinstance(decision, Denied):
        raise Conflict(
            f"Tenant autonomy level forbids {what} ({decision.reason})",
            type="autonomy_level_forbids",
            title="Autonomy level forbids this action",
            extensions={"reason": decision.reason},
        )


async def require(session: AsyncSession, tenant_id: UUID, action: Action, *, what: str) -> None:
    raise_if_denied(await decide(session, tenant_id, action), what=what)


__all__ = ["current_level", "decide", "is_allowed", "raise_if_denied", "require"]
