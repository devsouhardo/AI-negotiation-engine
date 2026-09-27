"""The migration RLS helper installs a policy that actually isolates tenants.

Every assertion about what the policy hides runs as the ordinary probe role in
tests/rls/probe.py, never as the owning superuser, which Postgres exempts from
row level security.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import cast

import asyncpg
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from app.config import Settings
from app.db.engine import _async_database_url
from app.db.tenant import with_tenant
from app.migrations.rls import MigrationOps, disable_tenant_rls, enable_tenant_rls, policy_name
from app.models.tenant import AppUser, Membership, Role, Tenant
from sqlalchemy import select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.conftest import migrate_as
from tests.rls.probe import admin_connection, create_probe_role, drop_probe_role, probe_url

_LABEL = "rls-helper"


class _RecordingOperations:
    """Stands in for Alembic's Operations so the helper can be called with no database."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement: object) -> None:
        self.statements.append(str(statement))


@pytest.fixture(scope="module")
def database_url(settings: Settings) -> str:
    url = settings.DATABASE_URL_TEST
    if url is None:
        pytest.skip("DATABASE_URL_TEST is required for RLS helper tests")
    return str(url)


@pytest.fixture(scope="module")
def alembic_config() -> Config:
    return Config(str(Path(__file__).parents[2] / "alembic.ini"))


@pytest.fixture(scope="module")
def admin_database_url(settings: Settings, database_url: str) -> str:
    """A DDL/CREATEROLE-capable connection, distinct from database_url once that
    points at a real NOSUPERUSER NOBYPASSRLS role like apron_app."""

    return str(settings.DATABASE_URL_TEST_MIGRATE or database_url)


@pytest.fixture(scope="module", autouse=True)
def migrated_database(
    database_url: str, admin_database_url: str, alembic_config: Config
) -> Iterator[None]:
    """Bring the schema to head: an earlier module may have left it elsewhere."""

    with migrate_as(admin_database_url):
        command.upgrade(alembic_config, "head")
    asyncio.run(create_probe_role(admin_database_url))
    try:
        yield
    finally:
        # A raw asyncpg admin_connection never sets app.tenant_id, so this
        # cross-tenant cleanup needs a role that bypasses RLS outright; on
        # database_url itself (apron_app) it would silently match zero rows.
        asyncio.run(_delete_fixtures(admin_database_url))
        asyncio.run(drop_probe_role(admin_database_url))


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
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    async_engine = create_async_engine(_async_database_url(database_url), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


@pytest_asyncio.fixture
async def probe_engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    async_engine = create_async_engine(probe_url(database_url), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _two_tenants_with_memberships(engine: AsyncEngine) -> tuple[uuid.UUID, uuid.UUID]:
    """One membership row per tenant, written through their own tenant contexts."""

    suffix = uuid.uuid4().hex[:8]
    async with AsyncSession(bind=engine, expire_on_commit=False) as session:
        tenants = [
            Tenant.new(name=f"RLS {label} {suffix}", auth_org_id=f"org-{_LABEL}-{label}-{suffix}")
            for label in ("a", "b")
        ]
        user = AppUser(auth_user_id=f"user-{_LABEL}-{suffix}", email=f"{suffix}@example.test")
        session.add_all([*tenants, user])
        await session.commit()
        for tenant in tenants:
            async with with_tenant(session, tenant.id):
                session.add(Membership(tenant_id=tenant.id, user_id=user.id, role=Role.BUYER))
        return tenants[0].id, tenants[1].id


async def _policies(connection: asyncpg.Connection, table: str) -> list[str]:
    rows = await connection.fetch("SELECT policyname FROM pg_policies WHERE tablename = $1", table)
    return [str(row["policyname"]) for row in rows]


async def test_helper_creates_policy_and_forces_rls(database_url: str) -> None:
    connection = await admin_connection(database_url)
    try:
        flags = await connection.fetchrow(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'membership'"
        )
        policies = await _policies(connection, "membership")
    finally:
        await connection.close()

    assert flags is not None
    assert flags["relrowsecurity"] is True
    assert flags["relforcerowsecurity"] is True
    assert policies == [policy_name("membership")]


async def test_policy_blocks_cross_tenant_select_and_insert(
    engine: AsyncEngine, probe_engine: AsyncEngine
) -> None:
    tenant_a, tenant_b = await _two_tenants_with_memberships(engine)
    user_id = await _any_user_id(engine)

    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as session:
        async with with_tenant(session, tenant_a):
            visible = (await session.scalars(select(Membership.tenant_id))).all()
        assert list(visible) == [tenant_a]

        with pytest.raises(ProgrammingError, match="row-level security"):
            async with with_tenant(session, tenant_a):
                session.add(Membership(tenant_id=tenant_b, user_id=user_id, role=Role.BUYER))


async def test_no_context_returns_no_rows_not_error(
    engine: AsyncEngine, probe_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _two_tenants_with_memberships(engine)
    # The database policy is the control being tested here, one layer below the
    # application guard that normally refuses an unscoped tenant query.
    monkeypatch.setenv("ALLOW_UNSCOPED", "1")

    async with probe_engine.connect() as connection:
        # Deliberately after a transaction that did set the tenant: the setting
        # reverts to '' rather than NULL, and the policy has to keep failing closed.
        await connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
            {"tenant_id": str(uuid.uuid4())},
        )
        await connection.rollback()

        visible = (await connection.execute(select(Membership.tenant_id))).scalars().all()
        await connection.rollback()

    assert list(visible) == []


def test_helper_rejects_bad_identifier() -> None:
    operations = cast("MigrationOps", _RecordingOperations())

    with pytest.raises(ValueError, match="invalid table name"):
        enable_tenant_rls(operations, "x; drop table y")
    with pytest.raises(ValueError, match="invalid table name"):
        disable_tenant_rls(operations, "Membership")


async def test_downgrade_removes_policy(
    database_url: str, admin_database_url: str, alembic_config: Config
) -> None:
    # Use the explicit predecessor: later revisions must not change which
    # migration this helper test is proving.
    with migrate_as(admin_database_url):
        await asyncio.to_thread(command.downgrade, alembic_config, "0002")
    connection = await admin_connection(database_url)
    try:
        after_downgrade = await _policies(connection, "membership")
    finally:
        await connection.close()

    with migrate_as(admin_database_url):
        await asyncio.to_thread(command.upgrade, alembic_config, "head")
    connection = await admin_connection(database_url)
    try:
        after_upgrade = await _policies(connection, "membership")
    finally:
        await connection.close()

    assert after_downgrade == []
    assert after_upgrade == [policy_name("membership")]


async def _any_user_id(engine: AsyncEngine) -> uuid.UUID:
    async with AsyncSession(bind=engine, expire_on_commit=False) as session:
        user_id = await session.scalar(select(AppUser.id).limit(1))
    assert user_id is not None
    return user_id


COVERS: list[str] = []
