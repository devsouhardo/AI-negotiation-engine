"""FastAPI dependencies for role and permission checks."""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.permissions import Permission, has
from app.auth.principal import Principal, Role, current_principal
from app.db.session import get_session
from app.errors import Forbidden
from app.services.denials import record_denial, route_of


def require(perm: Permission) -> Callable[..., Awaitable[Principal]]:
    """Build a dependency that requires one permission from the current role."""

    async def dependency(
        request: Request,
        principal: Annotated[Principal, Depends(current_principal)],
        session: Annotated[AsyncSession, Depends(get_session)],
    ) -> Principal:
        if not has(principal, perm):
            await record_denial(
                session,
                action="auth.denied",
                tenant_id=principal.tenant_id,
                actor=principal,
                entity_type="app_user",
                entity_id=principal.user_id,
                details={
                    "route": route_of(request),
                    "required_permission": perm.value,
                    "role": principal.role.value,
                    "problem_type": Forbidden.type,
                },
                dedupe_key=("auth.denied", str(principal.user_id), route_of(request), perm.value),
            )
            raise Forbidden(f"requires {perm.value}")
        return principal

    return dependency


def require_role(role: Role | str) -> Callable[..., Awaitable[Principal]]:
    """Build a dependency that requires the current principal to have ``role``."""

    required_role = Role(role)

    async def dependency(
        request: Request,
        principal: Annotated[Principal, Depends(current_principal)],
        session: Annotated[AsyncSession, Depends(get_session)],
    ) -> Principal:
        if principal.role != required_role:
            await record_denial(
                session,
                action="auth.denied",
                tenant_id=principal.tenant_id,
                actor=principal,
                entity_type="app_user",
                entity_id=principal.user_id,
                details={
                    "route": route_of(request),
                    "required_role": required_role.value,
                    "role": principal.role.value,
                    "problem_type": Forbidden.type,
                },
                dedupe_key=(
                    "auth.denied",
                    str(principal.user_id),
                    route_of(request),
                    f"role:{required_role.value}",
                ),
            )
            raise Forbidden(f"requires role {required_role.value}")
        return principal

    return dependency


__all__ = ["require", "require_role"]
