"""Concurrent first sign-in must not 500 on JIT-provisioning.

Discovered as a genuine, pre-existing bug (not from any change in this PR)
during real e2e CI: several API calls fire in near lockstep right after a
browser signs in, and `_resolve_principal`'s AppUser/Membership provisioning
is a plain SELECT-then-INSERT, so the losing request's INSERT can hit a
UniqueViolationError instead of returning a Principal.
"""

import asyncio
import uuid

from app.auth.jwt import Claims
from app.auth.principal import Principal, _resolve_principal
from app.db.tenant import with_tenant
from app.models.tenant import AppUser, Membership, Tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


async def test_resolve_principal_survives_concurrent_first_sign_in(
    engine: AsyncEngine,
) -> None:
    org_id = str(uuid.uuid4())
    auth_user_id = str(uuid.uuid4())

    async with engine.connect() as connection:
        seed_session = AsyncSession(bind=connection, expire_on_commit=False)
        seed_session.add(Tenant.new(name="Race Co", auth_org_id=org_id))
        await seed_session.commit()
        await seed_session.close()

    claims = Claims(
        sub=auth_user_id,
        email="race@example.test",
        name="Race User",
        is_operator=False,
        org_id=org_id,
        org_role="member",
        iss="test",
        aud="test",
        exp=9999999999,
        iat=0,
    )

    async def resolve() -> Principal:
        async with engine.connect() as connection:
            session = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                return await _resolve_principal(session, claims)
            finally:
                await session.close()

    results = await asyncio.gather(resolve(), resolve(), return_exceptions=True)
    errors = [result for result in results if isinstance(result, BaseException)]
    assert errors == []
    principals = [result for result in results if isinstance(result, Principal)]
    assert principals[0].user_id == principals[1].user_id

    async with engine.connect() as connection:
        check_session = AsyncSession(bind=connection, expire_on_commit=False)
        users = (
            await check_session.scalars(select(AppUser).where(AppUser.auth_user_id == auth_user_id))
        ).all()
        assert len(users) == 1
        await check_session.commit()
        async with with_tenant(check_session, principals[0].tenant_id):
            memberships = (
                await check_session.scalars(
                    select(Membership).where(Membership.user_id == users[0].id)
                )
            ).all()
        assert len(memberships) == 1
        await check_session.close()
