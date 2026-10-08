"""Shared API test fixtures."""

import asyncio
import base64
import contextlib
import os
import re
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID

import asyncpg
import httpx
import jwt
import pytest
from alembic import command
from alembic.config import Config
from app.auth import principal
from app.config import Settings, get_settings
from app.db.engine import _async_database_url
from app.db.session import get_session
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.auth_schema import ensure_auth_member_stub_async
from tests.factories import BaseFactory

AuthRole = Literal["admin", "buyer"]
KeyPair = Ed25519PrivateKey


class _AuthContext:
    settings: Settings | None = None
    keypair: KeyPair | None = None


_auth_context = _AuthContext()


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _env_or(key: str, default: str) -> str:
    """Like ``os.environ.get(key, default)``, but a Doppler-injected empty
    string (present but unset) falls back to ``default`` too, not just an
    absent key."""

    return os.environ.get(key) or default


_SHARED_TEST_DATABASE = "apron_test"


def checkout_slug() -> str:
    """This git checkout's directory name as an identifier fragment. Roles are
    cluster-wide, so a test role needs it as much as the database does."""

    return re.sub(r"[^a-z0-9]+", "_", Path(__file__).resolve().parents[3].name.lower())[:40]


def _checkout_database_name() -> str:
    """``apron_test_<checkout>``: one test database per git checkout, so
    parallel worktrees never migrate, downgrade or truncate each other's schema
    (signals/parallel-worktrees-share-dev-postgres.md)."""

    return f"{_SHARED_TEST_DATABASE}_{checkout_slug()}"


def _per_checkout(url: str) -> str:
    """Point a URL at a shared database (dev ``apron`` or ``apron_test``) at this
    checkout's own test database instead. CI (one checkout per runner), an
    explicit other database name, and ``APRON_TEST_SHARED_DB=1`` are left alone."""

    parsed = make_url(url)
    if os.environ.get("CI") or os.environ.get("APRON_TEST_SHARED_DB"):
        return url
    if parsed.database not in ("apron", _SHARED_TEST_DATABASE):
        return url
    return parsed.set(database=_checkout_database_name()).render_as_string(hide_password=False)


async def _ensure_database(admin_url: str) -> None:
    """Create this checkout's test database on first use, bootstrapped like
    ``apron_test`` in infra/postgres/init.sql. ``admin_url`` must be a
    superuser (DATABASE_URL_TEST_MIGRATE, ``apron`` locally)."""

    parsed = make_url(admin_url).set(drivername="postgresql")
    name = parsed.database
    if name is None or name in ("apron", _SHARED_TEST_DATABASE):
        return
    server = await asyncpg.connect(parsed.set(database="postgres").render_as_string(False))
    try:
        if not await server.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name):
            with contextlib.suppress(asyncpg.DuplicateDatabaseError):
                await server.execute(f'CREATE DATABASE "{name}" OWNER apron')
            await server.execute(f'GRANT CONNECT ON DATABASE "{name}" TO apron_app')
    finally:
        await server.close()
    database = await asyncpg.connect(parsed.render_as_string(False))
    try:
        await database.execute("CREATE EXTENSION IF NOT EXISTS vector")
    finally:
        await database.close()


def _settings_values() -> dict[str, object]:
    database_url_test = _per_checkout(
        _env_or("DATABASE_URL_TEST", "postgresql://apron:apron@localhost:5432/apron_test")
    )
    optional = {
        name: _per_checkout(os.environ[name])
        for name in ("DATABASE_URL_TEST_MIGRATE", "DATABASE_URL_TEST_POOLED")
        if os.environ.get(name)
    }
    return {
        "DATABASE_URL": database_url_test,
        "DATABASE_URL_POOLED": database_url_test,
        "DATABASE_URL_TEST": database_url_test,
        **optional,
        "AUTH_JWKS_URL": _env_or("AUTH_JWKS_URL", "http://auth.example.test/.well-known/jwks.json"),
        "AUTH_ISSUER": _env_or("AUTH_ISSUER", "http://auth.example.test"),
        "AUTH_AUDIENCE": _env_or("AUTH_AUDIENCE", "http://api.example.test"),
        "AI_MODEL": _env_or("AI_MODEL", "test-model"),
        "ENV": _env_or("ENV", "local"),
        "APP_BASE_URL": _env_or("APP_BASE_URL", "http://localhost:8000"),
        "WEB_BASE_URL": _env_or("WEB_BASE_URL", "http://localhost:5173"),
        "WEB_STAGING_BASE_URL": _env_or("WEB_STAGING_BASE_URL", "https://staging.example.test"),
        "INBOUND_EMAIL_HMAC_SECRET": _env_or(
            "INBOUND_EMAIL_HMAC_SECRET", "test-inbound-email-secret-key"
        ),
        "INBOUND_EMAIL_DOMAIN": _env_or("INBOUND_EMAIL_DOMAIN", "inbound.example.test"),
        "STORAGE_ENDPOINT": _env_or("STORAGE_ENDPOINT", "http://localhost:9000"),
        "STORAGE_BUCKET": _env_or("STORAGE_BUCKET", "apron-test"),
        "STORAGE_ACCESS_KEY": _env_or("STORAGE_ACCESS_KEY", "apron"),
        "STORAGE_SECRET_KEY": _env_or("STORAGE_SECRET_KEY", "apronapron"),
    }


@pytest.fixture(scope="session")
def settings() -> Iterator[Settings]:
    """Build deterministic settings and expose them to Alembic's config loader."""

    values = _settings_values()
    monkeypatch = pytest.MonkeyPatch()
    try:
        for name, value in values.items():
            monkeypatch.setenv(name, str(value))
        get_settings.cache_clear()
        resolved = Settings(_env_file=None, **cast("dict[str, Any]", values))
        _auth_context.settings = resolved
        yield resolved
    finally:
        _auth_context.settings = None
        get_settings.cache_clear()
        monkeypatch.undo()


@contextlib.contextmanager
def migrate_as(url: str) -> Iterator[None]:
    """Run an Alembic ``command.upgrade``/``downgrade`` call as a privileged role.

    ``app/migrations/env.py`` never consults the Alembic ``Config`` object for
    its connection URL, only ``app.config.get_settings()``, so the only way to
    thread a DDL-capable role through a migration call from a test is to
    monkeypatch the ``DATABASE_URL_MIGRATE`` environment variable it prefers
    around that call, clearing the ``get_settings`` cache on both sides so the
    override neither leaks in late nor lingers after.
    """

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("DATABASE_URL_MIGRATE", url)
    get_settings.cache_clear()
    try:
        yield
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.fixture(scope="session")
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    """Migrate the shared test database once, then dispose it after the suite.

    Migrations run through DATABASE_URL_TEST_MIGRATE when set (a DDL-capable
    role such as the superuser apron, distinct from a DATABASE_URL_TEST that
    points at a real NOSUPERUSER NOBYPASSRLS role like apron_app, which has no
    DDL rights). The AsyncEngine handed to every db/client fixture always binds
    to DATABASE_URL_TEST itself, so application code queries as whatever role
    that URL names. When DATABASE_URL_TEST_MIGRATE is unset, both jobs run
    through DATABASE_URL_TEST, today's behavior.
    """

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        raise RuntimeError("DATABASE_URL_TEST is required for API tests")
    migrate_url = str(settings.DATABASE_URL_TEST_MIGRATE or database_url)
    test_engine = create_async_engine(
        _async_database_url(str(database_url)),
        poolclass=NullPool,
    )
    await _ensure_database(migrate_url)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    await ensure_auth_member_stub_async(migrate_url)
    with migrate_as(migrate_url):
        await asyncio.to_thread(command.upgrade, config, "head")
    try:
        yield test_engine
    finally:
        try:
            if not os.environ.get("APRON_TEST_KEEP_SCHEMA"):
                with migrate_as(migrate_url):
                    await asyncio.to_thread(command.downgrade, config, "base")
        finally:
            await test_engine.dispose()


@pytest.fixture(autouse=True)
def _token_role_is_membership(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Most tests have no auth service; the membership is whatever the token claims.
    Tests marked auth_membership read the real auth.member (#660)."""
    if request.node.get_closest_marker("auth_membership") is not None:
        return

    if hasattr(principal, "_auth_member_role"):

        async def from_claims(session: Any, claims: Any) -> Any:
            return principal._role_from_claims(claims)

        monkeypatch.setattr(principal, "_auth_member_role", from_claims)


@pytest.fixture
async def db(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Provide a session inside an outer transaction rolled back per test."""

    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )
        BaseFactory.__async_session__ = session
        try:
            yield session
        finally:
            BaseFactory.__async_session__ = None
            await session.close()
            await transaction.rollback()


@pytest.fixture
async def app(
    settings: Settings,
    db: AsyncSession,
    jwks_transport: httpx.MockTransport,
) -> AsyncIterator[FastAPI]:
    """Create an app whose database dependency shares the test transaction."""

    from app.main import create_app  # noqa: PLC0415

    application = create_app(settings)
    application.dependency_overrides[get_session] = lambda: db
    application.state.jwks_transport = jwks_transport
    try:
        yield application
    finally:
        application.dependency_overrides.clear()
        await application.state.rate_limit_engine.dispose()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client


@pytest.fixture(scope="session")
def test_keypair() -> KeyPair:
    """Generate one Ed25519 key pair for the test session."""

    _auth_context.keypair = Ed25519PrivateKey.generate()
    return _auth_context.keypair


@pytest.fixture
def jwks_transport(settings: Settings, test_keypair: KeyPair) -> httpx.MockTransport:
    """Serve the session public key at the configured JWKS URL."""

    return jwks_mock_transport(settings, test_keypair)


def jwks_mock_transport(settings: Settings, test_keypair: KeyPair) -> httpx.MockTransport:
    """The ``jwks_transport`` fixture's transport, for session-scoped fixtures that call the API."""

    public_key = test_keypair.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    jwk = {
        "kty": "OKP",
        "crv": "Ed25519",
        "x": _b64url(public_key),
        "use": "sig",
        "alg": "EdDSA",
        "kid": "test-key",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) != settings.AUTH_JWKS_URL:
            return httpx.Response(404, request=request)
        return httpx.Response(200, json={"keys": [jwk]}, request=request)

    return httpx.MockTransport(handler)


def auth_headers(
    tenant_id: UUID,
    role: AuthRole,
    *,
    user_id: str = "user_test",
    org_id: str | None = None,
    is_operator: bool = False,
) -> dict[str, str]:
    """Sign a test EdDSA JWT accepted by the API's planned JWKS verifier."""

    if _auth_context.settings is None or _auth_context.keypair is None:
        raise RuntimeError("settings and test_keypair fixtures must be active")
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "sub": user_id,
        "email": f"{user_id}@example.test",
        "name": "Test User",
        "org_id": org_id if org_id is not None else f"org_{tenant_id.hex[:12]}",
        "org_role": "admin" if role == "admin" else "member",
        "is_operator": is_operator,
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "iss": _auth_context.settings.AUTH_ISSUER,
    }
    if _auth_context.settings.AUTH_AUDIENCE is not None:
        claims["aud"] = _auth_context.settings.AUTH_AUDIENCE
    token = jwt.encode(
        claims,
        _auth_context.keypair,
        algorithm="EdDSA",
        headers={"kid": "test-key"},
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(name="auth_headers")
def auth_headers_fixture(
    settings: Settings, test_keypair: KeyPair
) -> Callable[..., dict[str, str]]:
    """Expose auth_headers as a fixture-friendly callable for API tests."""

    del settings, test_keypair
    return auth_headers
