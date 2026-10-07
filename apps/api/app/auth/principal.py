"""Current-user dependency and principal endpoint."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import (
    VERIFIED_CLAIMS_SCOPE_KEY,
    Claims,
    RequestTokenVerification,
    TokenVerificationError,
    verify_token,
)
from app.auth.permissions import ROLE_PERMISSIONS, Permission
from app.config import Settings, get_settings
from app.db.session import get_session
from app.errors import Forbidden, Unauthenticated
from app.logging import bind_tenant, bind_user
from app.models.tenant import AppUser, Membership, Role, Tenant

router = APIRouter(tags=["auth"])


class Principal(BaseModel):
    """The verified local identity attached to an API request."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    user_id: UUID
    role: Role
    is_operator: bool


class PermissionsResponse(BaseModel):
    """Permissions granted to the authenticated principal's role."""

    permissions: list[Permission]


def _unauthenticated() -> Unauthenticated:
    return Unauthenticated("A valid bearer token is required")


_ROLE_RANK = {Role.BUYER: 0, Role.ADMIN: 1}


def _role_from_org_role(org_role: str | None) -> Role:
    if org_role in {"owner", "admin"}:
        return Role.ADMIN
    if org_role == "member":
        return Role.BUYER
    raise TokenVerificationError("JWT organization role is invalid")


def _role_from_claims(claims: Claims) -> Role:
    return _role_from_org_role(claims.org_role)


_AUTH_MEMBER_ROLES = text(
    'SELECT role FROM auth.member WHERE "userId" = :user_id AND "organizationId" = :org_id'
)


async def _auth_member_role(session: AsyncSession, claims: Claims) -> Role | None:
    """The caller's current role in the auth service's own membership table.

    Returns None when the caller is not a member of the organization.
    """
    if claims.org_id is None:
        return None
    try:
        user_uuid = UUID(claims.sub)
        org_uuid = UUID(claims.org_id)
    except (ValueError, TypeError, AttributeError):
        return None

    result = await session.execute(
        _AUTH_MEMBER_ROLES,
        {"user_id": user_uuid, "org_id": org_uuid},
    )
    rows = result.scalars().all()
    if not rows:
        return None

    strongest: Role | None = None
    for row in rows:
        for raw_part in row.split(","):
            part = raw_part.strip()
            if part in {"owner", "admin"}:
                return Role.ADMIN
            if part == "member":
                strongest = Role.BUYER
    return strongest


async def _deny(
    session: AsyncSession,
    claims: Claims,
    route: str | None,
    problem: Forbidden,
) -> Forbidden:
    from app.services.denials import record_denial  # noqa: PLC0415 -- denials imports this module

    await record_denial(
        session,
        action="auth.denied",
        tenant_id=None,
        actor=None,
        entity_type="tenant",
        entity_id=None,
        details={
            "auth_org_id": claims.org_id,
            "auth_user_id": claims.sub,
            "route": route,
            "problem_type": problem.type,
            "org_role": claims.org_role,
        },
        dedupe_key=(
            "auth.denied",
            claims.sub,
            claims.org_id or "",
            route or "",
            problem.type,
        ),
    )
    return problem


async def _resolve_principal(
    session: AsyncSession,
    claims: Claims,
    *,
    route: str | None = None,
) -> Principal:
    if claims.org_id is None:
        raise await _deny(
            session,
            claims,
            route,
            Forbidden(
                "The token has no active organization",
                type="no_organization",
                title="Organization required",
            ),
        )
    claimed_role = _role_from_claims(claims)
    tenant = await session.scalar(select(Tenant).where(Tenant.auth_org_id == claims.org_id))
    if tenant is None:
        raise await _deny(
            session,
            claims,
            route,
            Forbidden(
                "The organization is not provisioned",
                type="tenant_not_provisioned",
                title="Tenant not provisioned",
            ),
        )
    # Captured once as plain values: a race's rollback() expires every ORM
    # object in the session, and a later synchronous attribute read (tenant.id)
    # would otherwise trigger an implicit lazy-load outside any awaited context.
    tenant_id = tenant.id

    stored_role = await _auth_member_role(session, claims)
    if stored_role is None or _ROLE_RANK[stored_role] < _ROLE_RANK[claimed_role]:
        raise await _deny(
            session,
            claims,
            route,
            Forbidden(
                "The organization membership behind this token was removed or changed",
                type="membership_revoked",
                title="Membership changed",
            ),
        )

    user = await session.scalar(select(AppUser).where(AppUser.auth_user_id == claims.sub))
    if user is None:
        user = AppUser(
            auth_user_id=claims.sub,
            email=claims.email,
            name=claims.name,
            is_operator=claims.is_operator,
        )
        session.add(user)
        try:
            await session.flush()
        except IntegrityError:
            # Two requests can both JIT-provision the same brand-new user at once
            # (real: a browser fires several API calls right after sign-in). The
            # loser's INSERT conflicts; re-read the winner's row instead of 500ing.
            await session.rollback()
            user = await session.scalar(select(AppUser).where(AppUser.auth_user_id == claims.sub))
            if user is None:
                raise
    else:
        user.email = claims.email
        user.name = claims.name
        user.is_operator = claims.is_operator
    user_id = user.id

    # Tenant and app_user are not tenant-scoped. The membership row is, so it is
    # written inside the tenant context its RLS policy checks against, which
    # needs a transaction of its own: with_tenant opens one.
    from app.db.tenant import with_tenant  # noqa: PLC0415 -- with_tenant imports this module

    await session.commit()
    try:
        async with with_tenant(session, tenant_id):
            membership = await session.scalar(
                select(Membership).where(
                    Membership.tenant_id == tenant_id,
                    Membership.user_id == user_id,
                )
            )
            if membership is None:
                session.add(Membership(tenant_id=tenant_id, user_id=user_id, role=stored_role))
            elif membership.role != stored_role:
                membership.role = stored_role
    except IntegrityError:
        # Same race as above, for the membership row: the concurrent request
        # that won already created it, so nothing further to do here. rollback()
        # first: with_tenant's own session.begin() failed mid-commit and left the
        # session believing a transaction is still open.
        await session.rollback()
        async with with_tenant(session, tenant_id):
            membership = await session.scalar(
                select(Membership).where(
                    Membership.tenant_id == tenant_id,
                    Membership.user_id == user_id,
                )
            )
            if membership is None:
                raise

    bind_tenant(str(tenant_id))
    bind_user(str(user_id))
    return Principal(
        tenant_id=tenant_id, user_id=user_id, role=claimed_role, is_operator=claims.is_operator
    )


async def verified_claims(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Claims:
    """Verify the request's bearer token and return its claims, with no tenant lookup.

    ``current_principal`` builds on this; tenant provisioning (#503) uses it
    alone because the tenant it resolves against does not exist yet.
    """

    authorization = request.headers.get("authorization")
    if authorization is None:
        raise _unauthenticated()
    scheme, separator, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not separator or not token or " " in token:
        raise _unauthenticated()

    cache = getattr(request.app.state, "jwks_cache", None)
    if cache is None:
        from app.auth.jwt import JwksCache  # noqa: PLC0415

        cache = JwksCache(settings.AUTH_JWKS_URL)
        request.app.state.jwks_cache = cache
    transport = getattr(request.app.state, "jwks_transport", None)
    try:
        state = request.scope.get("state", {})
        verified = state.get(VERIFIED_CLAIMS_SCOPE_KEY) if isinstance(state, dict) else None
        if isinstance(verified, RequestTokenVerification) and verified.token == token:
            if verified.claims is None:
                raise _unauthenticated()
            return verified.claims
        return await verify_token(
            token,
            settings=settings,
            cache=cache,
            transport=transport,
        )
    except TokenVerificationError as exc:
        raise _unauthenticated() from exc


async def current_principal(
    request: Request,
    claims: Annotated[Claims, Depends(verified_claims)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Principal:
    """Authenticate the request and resolve its local tenant membership."""

    from app.services.denials import route_of  # noqa: PLC0415 -- denials imports this module

    try:
        return await _resolve_principal(session, claims, route=route_of(request))
    except TokenVerificationError as exc:
        raise _unauthenticated() from exc


@router.get("/me", response_model=Principal)
async def me(
    principal: Annotated[Principal, Depends(current_principal)],
) -> Principal:
    """Return the caller's verified tenant-scoped identity."""

    return principal


@router.get("/me/permissions", response_model=PermissionsResponse)
async def me_permissions(
    principal: Annotated[Principal, Depends(current_principal)],
) -> PermissionsResponse:
    """Return the authenticated principal's role permissions."""

    permissions = sorted(ROLE_PERMISSIONS[principal.role], key=lambda permission: permission.value)
    return PermissionsResponse(permissions=permissions)


__all__ = [
    "PermissionsResponse",
    "Principal",
    "Role",
    "current_principal",
    "me",
    "me_permissions",
    "router",
    "verified_claims",
]
