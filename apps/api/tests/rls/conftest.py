"""Fixtures for the pooled RLS isolation proofs (issue 166).

Every session opened by these tests goes through ``DATABASE_URL_TEST_POOLED``
(or ``DATABASE_URL_POOLED`` when the test-specific override is absent), a
pgbouncer URL with ``pool_mode = transaction``, on an engine with ``pool_size=1`` and
``max_overflow=0``: with only one client slot available, two logical
``AsyncSession`` objects opened here can only ever be handed that slot one
after another, which is exactly the scenario a ``SET LOCAL`` leak between
tenants would show up in. ``NullPool`` would defeat the point -- it would
open a fresh connection per session instead of forcing reuse.

pgbouncer's userlist only authorizes the local superuser ``apron``, and
Postgres unconditionally exempts superusers from row level security, so a
query run as ``apron`` would "prove" isolation whether or not the policy did
anything. Every assertion here instead runs as ``tests.rls.probe.ROLE``: a
superuser may ``SET ROLE`` to any role without being a member of it, so each
block opens its transaction through ``app.db.tenant.with_tenant`` (the real
production code path) and then issues ``SET LOCAL ROLE`` before touching
``membership``, so the same transaction that carries the tenant context also
carries a role RLS cannot see through.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from app.config import Settings
from app.db.engine import _async_database_url
from app.db.tenant import with_tenant
from app.models.tenant import AppUser, Membership, Role, Tenant
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.conftest import migrate_as
from tests.rls.probe import ROLE, admin_connection, create_probe_role, drop_probe_role

__all__ = ["SET_PROBE_ROLE", "TenantPair", "make_tenant_pair"]

_LABEL = "rls-pooled"

# A bind parameter can't stand in for an identifier in SET ROLE; ROLE is the
# rls_probe_<checkout> from tests/rls/probe.py, never user input.
SET_PROBE_ROLE = text(f"SET LOCAL ROLE {ROLE}")


@pytest.fixture(scope="module")
def direct_database_url(settings: Settings) -> str:
    url = settings.DATABASE_URL_TEST
    if url is None:
        pytest.skip("DATABASE_URL_TEST is required for pooled RLS tests")
    return str(url)


@pytest.fixture(scope="module")
def pooled_database_url(settings: Settings, direct_database_url: str) -> str:
    url = settings.DATABASE_URL_TEST_POOLED or settings.DATABASE_URL_POOLED
    if url is None:
        pytest.skip(
            "DATABASE_URL_TEST_POOLED or DATABASE_URL_POOLED is required for pooled RLS tests"
        )
    pooled = str(url)
    if make_url(pooled).port == make_url(direct_database_url).port:
        pytest.fail(
            "DATABASE_URL_TEST_POOLED has the same port as DATABASE_URL_TEST "
            f"({make_url(pooled).port}): these tests must run through pgbouncer, "
            "not the direct connection"
        )
    return pooled


@pytest.fixture(scope="module", autouse=True)
def migrated_database(settings: Settings, direct_database_url: str) -> Iterator[None]:
    """Bring the schema to head and install the probe role once for the module.

    Both the upgrade and CREATE/DROP ROLE need a DDL-capable, CREATEROLE
    connection, which direct_database_url (DATABASE_URL_TEST) no longer is
    once it points at a real NOSUPERUSER NOBYPASSRLS role like apron_app.
    DATABASE_URL_TEST_MIGRATE supplies that role when configured; when unset
    this falls back to direct_database_url, today's behavior.
    """

    admin_url = str(settings.DATABASE_URL_TEST_MIGRATE or direct_database_url)
    with migrate_as(admin_url):
        command.upgrade(Config(str(Path(__file__).parents[2] / "alembic.ini")), "head")
    asyncio.run(create_probe_role(admin_url))
    try:
        yield
    finally:
        # A raw asyncpg admin_connection never sets app.tenant_id, so this
        # cross-tenant cleanup needs a role that bypasses RLS outright
        # (superuser locally/CI); on database_url itself (apron_app) it
        # would silently match zero rows and leave orphaned membership rows.
        asyncio.run(_delete_fixtures(admin_url))
        asyncio.run(drop_probe_role(admin_url))


async def _delete_fixtures(database_url: str) -> None:
    connection = await admin_connection(database_url)
    try:
        await connection.execute(
            "DELETE FROM membership WHERE tenant_id IN"
            " (SELECT id FROM tenant WHERE auth_org_id LIKE $1)",
            f"org-{_LABEL}-%",
        )
        await connection.execute("DELETE FROM tenant WHERE auth_org_id LIKE $1", f"org-{_LABEL}-%")
        await connection.execute(
            "DELETE FROM app_user WHERE auth_user_id LIKE $1", f"user-{_LABEL}-%"
        )
    finally:
        await connection.close()


@pytest_asyncio.fixture
async def direct_engine(direct_database_url: str) -> AsyncIterator[AsyncEngine]:
    """Plain, unpooled connection used only to seed and verify fixture data."""

    engine = create_async_engine(_async_database_url(direct_database_url), poolclass=NullPool)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def pooled_engine(pooled_database_url: str) -> AsyncIterator[AsyncEngine]:
    """The one-slot pgbouncer-pooled engine every isolation proof runs through."""

    engine = create_async_engine(
        _async_database_url(pooled_database_url),
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=False,
        connect_args={"statement_cache_size": 0, "prepared_statement_cache_size": 0},
    )
    try:
        yield engine
    finally:
        await engine.dispose()


class TenantPair:
    """Two tenants, one membership row each, and the user both rows point at."""

    __slots__ = ("tenant_a", "tenant_b", "user_id")

    def __init__(self, tenant_a: uuid.UUID, tenant_b: uuid.UUID, user_id: uuid.UUID) -> None:
        self.tenant_a = tenant_a
        self.tenant_b = tenant_b
        self.user_id = user_id


async def make_tenant_pair(engine: AsyncEngine) -> TenantPair:
    """Create two tenants with one membership each, written through their own contexts."""

    suffix = uuid.uuid4().hex[:8]
    async with AsyncSession(bind=engine, expire_on_commit=False) as session:
        tenant_a = Tenant.new(name=f"Pooled A {suffix}", auth_org_id=f"org-{_LABEL}-a-{suffix}")
        tenant_b = Tenant.new(name=f"Pooled B {suffix}", auth_org_id=f"org-{_LABEL}-b-{suffix}")
        user = AppUser(auth_user_id=f"user-{_LABEL}-{suffix}", email=f"{suffix}@example.test")
        session.add_all([tenant_a, tenant_b, user])
        await session.commit()
        for tenant in (tenant_a, tenant_b):
            async with with_tenant(session, tenant.id):
                session.add(Membership(tenant_id=tenant.id, user_id=user.id, role=Role.BUYER))
        return TenantPair(tenant_a.id, tenant_b.id, user.id)


@pytest_asyncio.fixture
async def two_tenants(direct_engine: AsyncEngine) -> TenantPair:
    return await make_tenant_pair(direct_engine)
