"""with_tenant() proves its SET LOCAL contract against a real Postgres database.

The blocks here own a top-level transaction on their own session rather than the
shared ``db`` fixture: ``SET LOCAL`` inside a savepoint survives RELEASE
SAVEPOINT, so "cleared after the block" is only observable when the block's
transaction really is the transaction.

``test_dependency_uses_principal_tenant`` runs the request through an ordinary
(``NOSUPERUSER NOBYPASSRLS``) role, because Postgres exempts superusers from RLS
and the local ``apron`` role is one: as ``apron`` the assertion would pass even
if the policy and the context did nothing.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Annotated
from uuid import UUID

import asyncpg
import httpx
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from app.config import Settings
from app.db.engine import _async_database_url
from app.db.guard import TenantContextMissing
from app.db.session import get_session
from app.db.tenant import TenantMismatch, tenant_session, with_tenant
from app.models.tenant import AppUser, Membership, Role, Tenant
from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.conftest import KeyPair, auth_headers

_PROBE_ROLE = "tenant_context_probe"
_PROBE_PASSWORD = "tenant-context-probe-local-only"  # noqa: S105 -- local test-only role
_TENANT_A = "org-tenant-context-a"
_TENANT_B = "org-tenant-context-b"
_USER = "user-tenant-context"

probe_router = APIRouter()


@probe_router.get("/_test/membership-tenants")
async def _membership_tenants(
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> list[str]:
    """Deliberately unfiltered: whatever comes back came back because of RLS."""

    rows = (await session.scalars(select(Membership.tenant_id))).all()
    return [str(row) for row in rows]


async def _admin_connection(database_url: str) -> asyncpg.Connection:
    url = make_url(database_url)
    return await asyncpg.connect(
        host=url.host,
        port=url.port,
        user=url.username,
        password=url.password,
        database=url.database,
    )


async def _setup_probe_role(database_url: str) -> None:
    connection = await _admin_connection(database_url)
    try:
        options = f"LOGIN PASSWORD '{_PROBE_PASSWORD}' NOSUPERUSER NOBYPASSRLS"
        await connection.execute(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{_PROBE_ROLE}') THEN
                    CREATE ROLE {_PROBE_ROLE} {options};
                ELSE
                    ALTER ROLE {_PROBE_ROLE} WITH {options};
                END IF;
            END
            $$;
            """
        )
        await connection.execute(
            f"GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO {_PROBE_ROLE}"
        )
    finally:
        await connection.close()


async def _teardown(database_url: str) -> None:
    connection = await _admin_connection(database_url)
    try:
        await connection.execute(
            "DELETE FROM membership WHERE tenant_id IN"
            " (SELECT id FROM tenant WHERE auth_org_id = ANY($1))",
            [_TENANT_A, _TENANT_B],
        )
        await connection.execute(
            "DELETE FROM tenant WHERE auth_org_id = ANY($1)", [_TENANT_A, _TENANT_B]
        )
        await connection.execute(
            "DELETE FROM app_user WHERE auth_user_id = ANY($1)", [_USER, f"{_USER}-other"]
        )
        await connection.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {_PROBE_ROLE}")
        await connection.execute(f"DROP ROLE IF EXISTS {_PROBE_ROLE}")
    finally:
        await connection.close()


@pytest.fixture(scope="module")
def database_url(settings: Settings) -> str:
    url = settings.DATABASE_URL_TEST
    if url is None:
        pytest.skip("DATABASE_URL_TEST is required for tenant context tests")
    return str(url)


@pytest.fixture(scope="module", autouse=True)
def migrated_database(database_url: str) -> Iterator[None]:
    """Bring the schema to head: an earlier module may have left it at base."""

    command.upgrade(Config(str(Path(__file__).parents[2] / "alembic.ini")), "head")
    asyncio.run(_setup_probe_role(database_url))
    try:
        yield
    finally:
        asyncio.run(_teardown(database_url))


@pytest_asyncio.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    async_engine = create_async_engine(_async_database_url(database_url), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


@pytest_asyncio.fixture
async def session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session that owns its transactions, unlike the savepoint-joined db fixture.

    Bound to one pinned connection so that "the same session" in
    test_setting_cleared_after_block really is one Postgres session.
    """

    async with (
        engine.connect() as connection,
        AsyncSession(bind=connection, expire_on_commit=False) as db_session,
    ):
        yield db_session


async def _current_setting(session: AsyncSession) -> str | None:
    value = await session.scalar(text("SELECT current_setting('app.tenant_id', true)"))
    return None if value is None else str(value)


async def test_set_local_visible_inside_block(session: AsyncSession) -> None:
    tenant_id = UUID("11111111-1111-1111-1111-111111111111")

    async with with_tenant(session, tenant_id) as scoped:
        assert await _current_setting(scoped) == str(tenant_id)


async def test_setting_cleared_after_block(session: AsyncSession) -> None:
    tenant_id = UUID("22222222-2222-2222-2222-222222222222")

    async with with_tenant(session, tenant_id):
        pass

    assert await _current_setting(session) == ""


async def test_unscoped_membership_query_raises(session: AsyncSession) -> None:
    """Proves the guard is actually attached to the engine, not just importable."""

    with pytest.raises(TenantContextMissing):
        await session.execute(select(Membership))
    await session.rollback()


async def test_nested_same_tenant_reuses_transaction(session: AsyncSession) -> None:
    tenant_id = UUID("33333333-3333-3333-3333-333333333333")

    async with with_tenant(session, tenant_id):
        outer = session.get_transaction()
        async with with_tenant(session, tenant_id) as inner_session:
            assert session.get_transaction() is outer
            assert await _current_setting(inner_session) == str(tenant_id)
        # The inner block must not have committed the outer one out from under it.
        assert session.in_transaction()
        assert await _current_setting(session) == str(tenant_id)


async def test_nested_different_tenant_raises(session: AsyncSession) -> None:
    first = UUID("44444444-4444-4444-4444-444444444444")
    second = UUID("55555555-5555-5555-5555-555555555555")

    async with with_tenant(session, first):
        with pytest.raises(TenantMismatch):
            async with with_tenant(session, second):
                pytest.fail("a nested block for another tenant must not open")


async def test_dependency_uses_principal_tenant(
    settings: Settings,
    test_keypair: KeyPair,
    jwks_transport: httpx.MockTransport,
    session: AsyncSession,
    database_url: str,
) -> None:
    from app.main import create_app  # noqa: PLC0415 -- importing it builds the module app

    tenant_a = Tenant.new(name="Context A", auth_org_id=_TENANT_A)
    tenant_b = Tenant.new(name="Context B", auth_org_id=_TENANT_B)
    other_user = AppUser(auth_user_id=f"{_USER}-other", email="other@example.test")
    session.add_all([tenant_a, tenant_b, other_user])
    await session.commit()
    async with with_tenant(session, tenant_b.id):
        session.add(Membership(tenant_id=tenant_b.id, user_id=other_user.id, role=Role.BUYER))

    probe_url = make_url(_async_database_url(database_url)).set(
        username=_PROBE_ROLE, password=_PROBE_PASSWORD
    )
    probe_engine = create_async_engine(probe_url, poolclass=NullPool)
    application = create_app(settings)
    application.include_router(probe_router)
    application.state.jwks_transport = jwks_transport
    del test_keypair  # only needed so auth_headers can sign against the served JWKS
    try:
        async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe_session:
            application.dependency_overrides[get_session] = lambda: probe_session
            transport = httpx.ASGITransport(app=application)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.get(
                    "/_test/membership-tenants",
                    headers=auth_headers(tenant_a.id, "admin", user_id=_USER, org_id=_TENANT_A),
                )
    finally:
        application.dependency_overrides.clear()
        await probe_engine.dispose()

    assert response.status_code == 200
    # tenant_b's membership exists and stays invisible: the policy read app.tenant_id.
    assert response.json() == [str(tenant_a.id)]
