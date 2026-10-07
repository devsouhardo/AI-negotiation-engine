"""Tests for immediate membership revocation and demotion enforcement (#660)."""

from collections.abc import AsyncIterator, Callable
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from app.config import Settings
from app.db.engine import _async_database_url
from app.db.tenant import with_tenant
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Membership, Role, Tenant
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

pytestmark = pytest.mark.auth_membership


@pytest_asyncio.fixture
async def auth_engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    admin_url = str(settings.DATABASE_URL_TEST_MIGRATE or settings.DATABASE_URL_TEST)
    engine = create_async_engine(_async_database_url(admin_url), poolclass=NullPool)
    try:
        yield engine
    finally:
        await engine.dispose()


async def insert_auth_member(
    auth_engine: AsyncEngine,
    *,
    user_id: UUID,
    org_id: UUID,
    role: str,
) -> None:
    async with auth_engine.begin() as conn:
        await conn.execute(
            text(
                'INSERT INTO auth.member (id, "organizationId", "userId", role)'
                " VALUES (:id, :org_id, :user_id, :role)"
            ),
            {"id": uuid4(), "org_id": org_id, "user_id": user_id, "role": role},
        )


async def update_auth_member_role(
    auth_engine: AsyncEngine,
    *,
    user_id: UUID,
    org_id: UUID,
    role: str,
) -> None:
    async with auth_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE auth.member SET role = :role"
                ' WHERE "organizationId" = :org_id AND "userId" = :user_id'
            ),
            {"org_id": org_id, "user_id": user_id, "role": role},
        )


async def delete_auth_member(
    auth_engine: AsyncEngine,
    *,
    org_id: UUID,
) -> None:
    async with auth_engine.begin() as conn:
        await conn.execute(
            text('DELETE FROM auth.member WHERE "organizationId" = :org_id'),
            {"org_id": org_id},
        )


async def test_removed_member_token_is_refused(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    org_uuid = uuid4()
    user_uuid = uuid4()
    tenant = Tenant.new(name=f"Revoke test {org_uuid.hex[:8]}", auth_org_id=str(org_uuid))
    db.add(tenant)
    await db.flush()

    await insert_auth_member(auth_engine, user_id=user_uuid, org_id=org_uuid, role="member")
    try:
        headers = auth_headers(tenant.id, "buyer", user_id=str(user_uuid), org_id=str(org_uuid))

        # Control: valid membership allows requests
        res = await client.get("/suppliers", headers=headers)
        assert res.status_code == 200

        # Simulate organization/remove-member by deleting the row
        await delete_auth_member(auth_engine, org_id=org_uuid)

        # Same token is now refused
        res_suppliers = await client.get("/suppliers", headers=headers)
        assert res_suppliers.status_code == 403
        assert res_suppliers.json()["type"] == "membership_revoked"

        res_opps = await client.get("/opportunities", headers=headers)
        assert res_opps.status_code == 403
        assert res_opps.json()["type"] == "membership_revoked"

        res_me = await client.get("/me", headers=headers)
        assert res_me.status_code == 403
        assert res_me.json()["type"] == "membership_revoked"

        ghost_name = f"Ghost Supplier {uuid4()}"
        res_post = await client.post("/suppliers", headers=headers, json={"name": ghost_name})
        assert res_post.status_code == 403
        assert res_post.json()["type"] == "membership_revoked"

        # Verify no supplier was created in the tenant
        await db.commit()
        async with with_tenant(db, tenant.id):
            supplier = await db.scalar(select(Supplier).where(Supplier.name == ghost_name))
            assert supplier is None
    finally:
        await delete_auth_member(auth_engine, org_id=org_uuid)


async def test_demoted_admin_token_cannot_write_policy(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    org_uuid = uuid4()
    user_uuid = uuid4()
    tenant = Tenant.new(name=f"Policy test {org_uuid.hex[:8]}", auth_org_id=str(org_uuid))
    db.add(tenant)
    await db.flush()

    await insert_auth_member(auth_engine, user_id=user_uuid, org_id=org_uuid, role="admin")
    try:
        admin_headers = auth_headers(
            tenant.id, "admin", user_id=str(user_uuid), org_id=str(org_uuid)
        )

        # Control: admin can read /me and is admin
        res_me = await client.get("/me", headers=admin_headers)
        assert res_me.status_code == 200
        assert res_me.json()["role"] == "admin"

        # Demote admin to member in auth.member
        await update_auth_member_role(
            auth_engine, user_id=user_uuid, org_id=org_uuid, role="member"
        )

        # Stale admin token is refused for policy write and /me
        res_put = await client.put(
            "/policy", headers=admin_headers, json={"min_supplier_score": 61}
        )
        assert res_put.status_code == 403
        assert res_put.json()["type"] == "membership_revoked"

        res_me_denied = await client.get("/me", headers=admin_headers)
        assert res_me_denied.status_code == 403
        assert res_me_denied.json()["type"] == "membership_revoked"

        # Newly minted buyer token works
        buyer_headers = auth_headers(
            tenant.id, "buyer", user_id=str(user_uuid), org_id=str(org_uuid)
        )
        res_get = await client.get("/policy", headers=buyer_headers)
        assert res_get.status_code == 200
        assert res_get.json()["min_supplier_score"] != 61
    finally:
        await delete_auth_member(auth_engine, org_id=org_uuid)


async def test_comma_separated_roles_use_the_strongest(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    org_uuid = uuid4()
    user_uuid = uuid4()
    tenant = Tenant.new(name=f"Roles test {org_uuid.hex[:8]}", auth_org_id=str(org_uuid))
    db.add(tenant)
    await db.flush()

    await insert_auth_member(auth_engine, user_id=user_uuid, org_id=org_uuid, role="member,admin")
    try:
        admin_headers = auth_headers(
            tenant.id, "admin", user_id=str(user_uuid), org_id=str(org_uuid)
        )
        res = await client.get("/me", headers=admin_headers)
        assert res.status_code == 200
        assert res.json()["role"] == "admin"
    finally:
        await delete_auth_member(auth_engine, org_id=org_uuid)


async def test_promoted_member_keeps_token_role_until_next_mint(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    org_uuid = uuid4()
    user_uuid = uuid4()
    tenant = Tenant.new(name=f"Promote test {org_uuid.hex[:8]}", auth_org_id=str(org_uuid))
    db.add(tenant)
    await db.flush()

    # User is promoted to admin in auth.member
    await insert_auth_member(auth_engine, user_id=user_uuid, org_id=org_uuid, role="admin")
    try:
        # Token minted before promotion (claims member / buyer)
        buyer_headers = auth_headers(
            tenant.id, "buyer", user_id=str(user_uuid), org_id=str(org_uuid)
        )
        res = await client.get("/me", headers=buyer_headers)
        assert res.status_code == 200
        assert res.json()["role"] == "buyer"

        # The local Membership.role mirrors auth.member (admin), not the claim
        user_row = await db.scalar(select(AppUser).where(AppUser.auth_user_id == str(user_uuid)))
        assert user_row is not None
        await db.commit()
        async with with_tenant(db, tenant.id):
            membership = await db.scalar(
                select(Membership).where(
                    Membership.tenant_id == tenant.id,
                    Membership.user_id == user_row.id,
                )
            )
            assert membership is not None
            assert membership.role == Role.ADMIN
    finally:
        await delete_auth_member(auth_engine, org_id=org_uuid)


async def test_non_uuid_subject_is_refused_not_500(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    org_uuid = uuid4()
    tenant = Tenant.new(name=f"Non-uuid test {org_uuid.hex[:8]}", auth_org_id=str(org_uuid))
    db.add(tenant)
    await db.flush()

    await insert_auth_member(auth_engine, user_id=uuid4(), org_id=org_uuid, role="member")
    try:
        headers = auth_headers(tenant.id, "buyer", user_id="user_test", org_id=str(org_uuid))
        res = await client.get("/me", headers=headers)
        assert res.status_code == 403
        assert res.json()["type"] == "membership_revoked"
    finally:
        await delete_auth_member(auth_engine, org_id=org_uuid)
