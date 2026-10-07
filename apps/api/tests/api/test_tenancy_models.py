"""Proves the tenant/app_user/membership tables and the first RLS policy.

Tenant isolation is only proven against a real Postgres database (RLS is a
database-level guarantee); DATABASE_URL_TEST must point at one.

The local dev/test Postgres role (``apron``) is a bootstrap superuser, and
Postgres unconditionally exempts superusers and BYPASSRLS roles from row
level security regardless of ``FORCE ROW LEVEL SECURITY``. Running the
isolation query as ``apron`` would therefore pass even if the policy did
nothing. The RLS assertions instead run through a dedicated, ordinary
(``NOSUPERUSER NOBYPASSRLS``) probe role created for this test module, so the
proof is real.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from app.config import get_settings
from app.db.engine import _async_database_url
from app.db.tenant import with_tenant
from app.models.tenant import AppUser, Membership, Role, Tenant
from sqlalchemy import inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from tests.conftest import checkout_slug

_PROBE_ROLE = f"tenancy_rls_probe_{checkout_slug()}"
_PROBE_PASSWORD = "tenancy-rls-probe-local-only"  # noqa: S105 -- local test-only role


def _probe_dsn(database_url: str) -> str:
    url = make_url(database_url).set(username=_PROBE_ROLE, password=_PROBE_PASSWORD)
    return url.render_as_string(hide_password=False)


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
        role_options = f"LOGIN PASSWORD '{_PROBE_PASSWORD}' NOSUPERUSER NOBYPASSRLS"
        await connection.execute(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{_PROBE_ROLE}') THEN
                    CREATE ROLE {_PROBE_ROLE} {role_options};
                ELSE
                    ALTER ROLE {_PROBE_ROLE} WITH {role_options};
                END IF;
            END
            $$;
            """
        )
        await connection.execute(f"GRANT SELECT ON membership TO {_PROBE_ROLE}")
    finally:
        await connection.close()


async def _teardown_probe_role(database_url: str) -> None:
    connection = await _admin_connection(database_url)
    try:
        await connection.execute(f"REVOKE ALL ON membership FROM {_PROBE_ROLE}")
        await connection.execute(f"DROP ROLE IF EXISTS {_PROBE_ROLE}")
    finally:
        await connection.close()


def _configure_test_env(monkeypatch: pytest.MonkeyPatch, database_url: str, admin_url: str) -> None:
    # This module probes the tables and the policy directly, one layer below the
    # application guard that requires with_tenant(); that guard is proven in
    # tests/unit/test_tenant_guard.py and tests/api/test_tenant_context.py.
    monkeypatch.setenv("ALLOW_UNSCOPED", "1")
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("DATABASE_URL_MIGRATE", admin_url)
    monkeypatch.setenv("DATABASE_URL_POOLED", database_url)
    monkeypatch.setenv("AUTH_JWKS_URL", "http://auth.example.test/jwks.json")
    monkeypatch.setenv("AUTH_ISSUER", "http://auth.example.test")
    monkeypatch.setenv("AI_MODEL", "migration-test-model")
    monkeypatch.setenv("ENV", "local")
    monkeypatch.setenv("APP_BASE_URL", "http://localhost:8000")
    monkeypatch.setenv("WEB_BASE_URL", "http://localhost:5173")
    get_settings.cache_clear()


@pytest.fixture(scope="module")
def database_url() -> str:
    url = os.environ.get("DATABASE_URL_TEST")
    if url is None:
        pytest.skip("DATABASE_URL_TEST is required for tenancy RLS tests")
    return url


@pytest.fixture(scope="module")
def admin_database_url(database_url: str) -> str:
    """A DDL/CREATEROLE-capable connection, distinct from database_url once that
    points at a real NOSUPERUSER NOBYPASSRLS role like apron_app."""

    return os.environ.get("DATABASE_URL_TEST_MIGRATE", database_url)


@pytest.fixture(scope="module", autouse=True)
def migrated_database(database_url: str, admin_database_url: str) -> Iterator[None]:
    monkeypatch = pytest.MonkeyPatch()
    _configure_test_env(monkeypatch, database_url, admin_database_url)
    config = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    command.upgrade(config, "head")
    asyncio.run(_setup_probe_role(admin_database_url))
    try:
        yield
    finally:
        asyncio.run(_teardown_probe_role(admin_database_url))
        command.downgrade(config, "base")
        monkeypatch.undo()


@pytest_asyncio.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    async_engine = create_async_engine(_async_database_url(database_url))
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


@pytest_asyncio.fixture
async def session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as db_session:
        yield db_session


def _unique(label: str) -> str:
    return f"{label}-{uuid.uuid4()}"


async def _create_tenant(session: AsyncSession, label: str) -> Tenant:
    tenant = Tenant.new(name=f"Tenant {label}", auth_org_id=_unique(f"org-{label}"))
    session.add(tenant)
    await session.commit()
    return tenant


async def _create_user(session: AsyncSession, label: str) -> AppUser:
    user = AppUser(auth_user_id=_unique(f"user-{label}"), email=f"{label}@example.com")
    session.add(user)
    await session.commit()
    return user


async def test_migration_creates_tables_and_citext(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        table_names = await connection.run_sync(
            lambda sync_connection: inspect(sync_connection).get_table_names()
        )
        extension_installed = (
            await connection.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'citext'"))
        ).scalar_one_or_none()

    assert {"tenant", "app_user", "membership"} <= set(table_names)
    assert extension_installed == 1


def test_ingest_key_generated_unique_24_chars() -> None:
    first = Tenant.new(name="Harbor Fresh Foods", auth_org_id=_unique("org"))
    second = Tenant.new(name="Riverside Produce", auth_org_id=_unique("org"))

    assert first.ingest_key != second.ingest_key
    assert 24 <= len(first.ingest_key) <= 32
    assert 24 <= len(second.ingest_key) <= 32


def test_slug_derived_and_validated() -> None:
    tenant = Tenant.new(name="Harbor Fresh Foods Ltd", auth_org_id=_unique("org"))
    assert tenant.slug == "harbor-fresh-foods-ltd"

    with pytest.raises(ValueError, match="invalid slug"):
        Tenant.new(name="Whatever", auth_org_id=_unique("org"), slug="NOT VALID!!")


async def test_duplicate_auth_org_id_rejected(session: AsyncSession) -> None:
    shared_org_id = _unique("org")
    session.add(Tenant.new(name="First", auth_org_id=shared_org_id))
    await session.commit()

    session.add(Tenant.new(name="Second", auth_org_id=shared_org_id))
    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()


async def test_membership_unique_per_tenant_user(session: AsyncSession) -> None:
    tenant = await _create_tenant(session, "unique-a")
    user = await _create_user(session, "unique-a")

    # membership carries tenant_id and is RLS-protected: an INSERT with no
    # app.tenant_id set fails the policy's WITH CHECK for any ordinary role,
    # not just this test's own row shape, so every write goes through
    # with_tenant() rather than a bare session.add()/commit().
    async with with_tenant(session, tenant.id):
        session.add(Membership(tenant_id=tenant.id, user_id=user.id, role=Role.BUYER))

    with pytest.raises(IntegrityError):
        async with with_tenant(session, tenant.id):
            session.add(Membership(tenant_id=tenant.id, user_id=user.id, role=Role.ADMIN))
    await session.rollback()


async def test_role_check_constraint(session: AsyncSession) -> None:
    tenant = await _create_tenant(session, "role")
    user = await _create_user(session, "role")

    with pytest.raises(IntegrityError):
        async with with_tenant(session, tenant.id):
            session.add(Membership(tenant_id=tenant.id, user_id=user.id, role="owner"))
    await session.rollback()


async def test_membership_rls_hides_other_tenant(session: AsyncSession, database_url: str) -> None:
    tenant_a = await _create_tenant(session, "rls-a")
    user_a = await _create_user(session, "rls-a")
    tenant_b = await _create_tenant(session, "rls-b")
    user_b = await _create_user(session, "rls-b")

    async with with_tenant(session, tenant_a.id):
        session.add(Membership(tenant_id=tenant_a.id, user_id=user_a.id, role=Role.ADMIN))
    async with with_tenant(session, tenant_b.id):
        session.add(Membership(tenant_id=tenant_b.id, user_id=user_b.id, role=Role.BUYER))

    probe_engine = create_async_engine(_probe_dsn(database_url))
    try:
        # Checked before any SET LOCAL on this connection: once a custom GUC
        # placeholder like app.tenant_id has been set once in a session, a
        # later reset reverts it to '' rather than NULL, which fails the
        # policy's ::uuid cast instead of hiding rows. Real pooled
        # connections avoid this because pgbouncer runs DISCARD ALL between
        # checkouts (infra/pgbouncer/pgbouncer.ini); a fresh connection here
        # reproduces that pristine state.
        async with probe_engine.connect() as connection:
            no_context_visible = (
                (await connection.execute(select(Membership.tenant_id))).scalars().all()
            )
            assert no_context_visible == []
            await connection.rollback()

        async with probe_engine.connect() as connection:
            await connection.execute(
                text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                {"tenant_id": str(tenant_a.id)},
            )
            visible = (await connection.execute(select(Membership.tenant_id))).scalars().all()
            assert visible == [tenant_a.id]
            await connection.rollback()
    finally:
        await probe_engine.dispose()


COVERS: list[str] = []
