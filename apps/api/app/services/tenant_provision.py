"""Create the API tenant for a new Better Auth organization, once (#503).

The tenant is always the verified JWT's organization. The first call writes
the tenant row (with a generated ingest key), the owner's user and membership,
the week-one settings and the audit rows in one transaction; any later call
for the same organization changes nothing and reports the existing tenant.
"""

import secrets
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import Claims
from app.auth.principal import Principal, _resolve_principal
from app.db.base import uuid7
from app.db.tenant import with_tenant
from app.errors import Conflict, Forbidden
from app.models.tenant import AppUser, Membership, Role, Tenant, _slugify
from app.schemas.settings import Region
from app.schemas.tenant_provision import TenantProvisionRead, TenantProvisionRequest
from app.services.audit import audit
from app.services.settings import get_or_create_settings, update_settings

_SLUG_MIN = 3
_SLUG_BASE_MAX = 31  # leaves room for "-" and an 8-character suffix inside the 40 limit


class _LostRace(Exception):  # noqa: N818 -- control flow, never leaves this module
    """The tenant insert conflicted; roll the transaction back and re-read."""


def _owner_org(claims: Claims) -> str:
    if claims.org_id is None:
        raise Forbidden(
            "The token has no active organization",
            type="no_organization",
            title="Organization required",
        )
    if claims.org_role != "owner":
        raise Forbidden("Only the organization owner can provision its tenant")
    return claims.org_id


async def _free_slug(session: AsyncSession, name: str) -> str:
    base = _slugify(name)
    if len(base) < _SLUG_MIN:
        base = f"org-{base}".rstrip("-")
    taken = await session.scalar(select(Tenant.id).where(Tenant.slug == base))
    if taken is None:
        return base
    return f"{base[:_SLUG_BASE_MAX].rstrip('-')}-{secrets.token_hex(4)}"


async def _existing(session: AsyncSession, claims: Claims, tenant: Tenant) -> TenantProvisionRead:
    # Plain values first: resolving the principal commits, which expires the row.
    name, slug = tenant.name, tenant.slug
    principal = await _resolve_principal(session, claims)
    async with with_tenant(session, principal.tenant_id):
        settings = await get_or_create_settings(session, principal.tenant_id)
        await audit(
            session,
            action="tenant.provision.replay",
            entity_type="tenant",
            entity_id=principal.tenant_id,
            actor=principal,
        )
        return TenantProvisionRead(
            tenant_id=principal.tenant_id,
            name=name,
            slug=slug,
            created=False,
            base_currency=settings.base_currency,
            region=Region(settings.region),
            retention_days=settings.retention_days,
        )


async def _upsert_user(session: AsyncSession, claims: Claims) -> UUID:
    statement = (
        insert(AppUser)
        .values(
            id=uuid7(),
            auth_user_id=claims.sub,
            email=claims.email,
            name=claims.name,
            is_operator=claims.is_operator,
        )
        .on_conflict_do_update(
            index_elements=[AppUser.auth_user_id],
            set_={"email": claims.email, "name": claims.name, "is_operator": claims.is_operator},
        )
        .returning(AppUser.id)
    )
    return (await session.execute(statement)).scalar_one()


async def _create(
    session: AsyncSession, claims: Claims, org_id: str, request: TenantProvisionRequest
) -> TenantProvisionRead:
    tenant_id = uuid7()
    slug = await _free_slug(session, request.name)
    await session.commit()
    async with with_tenant(session, tenant_id):
        inserted = await session.scalar(
            insert(Tenant)
            .values(
                id=tenant_id,
                name=request.name,
                slug=slug,
                auth_org_id=org_id,
                ingest_key=secrets.token_urlsafe(18),
            )
            .on_conflict_do_nothing()
            .returning(Tenant.id)
        )
        if inserted is None:
            raise _LostRace
        user_id = await _upsert_user(session, claims)
        session.add(Membership(tenant_id=tenant_id, user_id=user_id, role=Role.ADMIN))
        await session.flush()
        principal = Principal(
            tenant_id=tenant_id, user_id=user_id, role=Role.ADMIN, is_operator=claims.is_operator
        )
        settings = await update_settings(session, tenant_id, request.settings_patch(), principal)
        await audit(
            session,
            action="tenant.provision",
            entity_type="tenant",
            entity_id=tenant_id,
            after={
                "name": request.name,
                "slug": slug,
                "auth_org_id": org_id,
                "base_currency": settings.base_currency,
                "region": settings.region,
                "retention_days": settings.retention_days,
            },
            actor=principal,
        )
        return TenantProvisionRead(
            tenant_id=tenant_id,
            name=request.name,
            slug=slug,
            created=True,
            base_currency=settings.base_currency,
            region=Region(settings.region),
            retention_days=settings.retention_days,
        )


async def provision_tenant(
    session: AsyncSession, claims: Claims, request: TenantProvisionRequest
) -> TenantProvisionRead:
    """Provision the caller's organization, or report the tenant it already has."""

    org_id = _owner_org(claims)
    tenant = await session.scalar(select(Tenant).where(Tenant.auth_org_id == org_id))
    if tenant is not None:
        return await _existing(session, claims, tenant)
    try:
        return await _create(session, claims, org_id, request)
    except _LostRace:
        pass
    # A concurrent call for the same organization won, or another tenant took
    # the slug between the check and the insert.
    tenant = await session.scalar(select(Tenant).where(Tenant.auth_org_id == org_id))
    if tenant is None:
        raise Conflict("The organization slug is taken; retry", type="slug_taken")
    return await _existing(session, claims, tenant)


__all__ = ["provision_tenant"]
