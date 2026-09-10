"""FastAPI dependencies for role and permission checks."""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends

from app.auth.permissions import Permission, has
from app.auth.principal import Principal, Role, current_principal
from app.errors import Forbidden


def require(perm: Permission) -> Callable[..., Awaitable[Principal]]:
    """Build a dependency that requires one permission from the current role."""

    async def dependency(
        principal: Annotated[Principal, Depends(current_principal)],
    ) -> Principal:
        if not has(principal, perm):
            # TODO(#168): audit auth.denied via audit_log write helper once it exists
            raise Forbidden(f"requires {perm.value}")
        return principal

    return dependency


def require_role(role: Role | str) -> Callable[..., Awaitable[Principal]]:
    """Build a dependency that requires the current principal to have ``role``."""

    required_role = Role(role)

    async def dependency(
        principal: Annotated[Principal, Depends(current_principal)],
    ) -> Principal:
        if principal.role != required_role:
            # TODO(#168): audit auth.denied via audit_log write helper once it exists
            raise Forbidden(f"requires role {required_role.value}")
        return principal

    return dependency


__all__ = ["require", "require_role"]
