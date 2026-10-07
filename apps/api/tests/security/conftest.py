"""Fixtures for the cross-tenant fuzz sweep (issue 276).

Every request in this suite goes through the application's *real* session
dependency -- unlike ``tests/conftest.py::app``, ``get_session`` is never
overridden here. ``app/db/session.py::get_session`` always binds to
``app/db/engine.py::get_engine()``, which always binds to
``settings.DATABASE_URL_POOLED``, so the whole sweep exercises RLS through
the pgbouncer transaction-pooled path at the HTTP layer, exactly as issue 276
asks ("Run the whole sweep through DATABASE_URL_POOLED"), not a single
rolled-back test transaction.

Auth is a self-contained EdDSA JWT signer (a smaller copy of
``tests/conftest.py::auth_headers``): this package owns its fixtures
end-to-end rather than reaching into a sibling conftest's module-level
mutable singleton.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import httpx
import jwt
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from app.config import Settings, get_settings
from app.db.engine import get_engine, get_migrate_engine
from app.db.tenant import with_tenant
from app.jobs.queue import enqueue
from app.models.agent import AgentRun
from app.models.document import Document
from app.models.evidence import Evidence, EvidenceSourceType
from app.models.import_mapping import ImportMapping, TaxConvention, Template
from app.models.import_run import ImportRun
from app.models.mailbox import MailboxConnection
from app.models.opportunity import Opportunity, OpportunityConfidence, OpportunityKind
from app.models.price_observation import PriceObservation
from app.models.purchase import PurchaseOrder, PurchaseRequest
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Membership, Role
from app.seed.harbor_fresh import seed_tenant
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession
from tests.auth_schema import ensure_auth_member_stub
from tests.conftest import _ensure_database, _per_checkout, migrate_as
from tests.security.id_harvest import harvest_ids

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator

    from fastapi import FastAPI

__all__ = ["TenantsAB"]

TenantsAB = dict[str, tuple[Any, ...]]


def _env_or(key: str, default: str) -> str:
    """Like ``os.environ.get``, but a Doppler-injected empty string (present
    but unset) falls back to ``default`` too, not just an absent key."""

    return os.environ.get(key) or default


def _settings_values() -> dict[str, object]:
    pooled = _env_or(
        "DATABASE_URL_POOLED", "postgresql://apron_app:apron_app@localhost:6432/apron_test"
    )
    direct = _env_or("DATABASE_URL", pooled)
    test_direct = _env_or("DATABASE_URL_TEST", direct)
    values: dict[str, object] = {
        "DATABASE_URL": direct,
        "DATABASE_URL_POOLED": pooled,
        "DATABASE_URL_TEST": test_direct,
        "AUTH_JWKS_URL": _env_or("AUTH_JWKS_URL", "http://auth.example.test/.well-known/jwks.json"),
        "AUTH_ISSUER": _env_or("AUTH_ISSUER", "http://auth.example.test"),
        "AUTH_AUDIENCE": _env_or("AUTH_AUDIENCE", "http://api.example.test"),
        "AI_MODEL": _env_or("AI_MODEL", "test-model"),
        "ENV": _env_or("ENV", "local"),
        "APP_BASE_URL": _env_or("APP_BASE_URL", "http://localhost:8000"),
        "WEB_BASE_URL": _env_or("WEB_BASE_URL", "http://localhost:5173"),
        "INBOUND_EMAIL_HMAC_SECRET": _env_or(
            "INBOUND_EMAIL_HMAC_SECRET", "test-inbound-email-secret-key"
        ),
        "INBOUND_EMAIL_DOMAIN": _env_or("INBOUND_EMAIL_DOMAIN", "inbound.example.test"),
        "STORAGE_ENDPOINT": _env_or("STORAGE_ENDPOINT", "http://localhost:9000"),
        "STORAGE_BUCKET": _env_or("STORAGE_BUCKET", "apron-test"),
        "STORAGE_ACCESS_KEY": _env_or("STORAGE_ACCESS_KEY", "apron"),
        "STORAGE_SECRET_KEY": _env_or("STORAGE_SECRET_KEY", "apronapron"),
    }
    # The runtime URLs above default to apron_app, which owns nothing and has no
    # DDL rights. security_settings exports them into the environment, where
    # tests/conftest.py's `settings` picks DATABASE_URL_TEST up too, so without a
    # superuser default here both migrate fixtures (ours and its session `engine`,
    # whose teardown downgrades to base) would run as apron_app and fail with
    # "must be owner of relation ..." (#565).
    superuser = "postgresql://apron:apron@localhost:5432/apron_test"
    values["DATABASE_URL_MIGRATE"] = _env_or("DATABASE_URL_MIGRATE", superuser)
    values["DATABASE_URL_TEST_MIGRATE"] = _env_or("DATABASE_URL_TEST_MIGRATE", superuser)
    # This checkout's own database, never the shared dev or test one.
    resolved = {
        name: _per_checkout(str(value)) if name.startswith("DATABASE_URL") else value
        for name, value in values.items()
    }
    # The migrate engine seeds and reads back what the runtime engine serves, so
    # both must name one database. In a combined run (make test-api) the session
    # `settings` fixture in tests/conftest.py has already pointed DATABASE_URL* at
    # the test database but leaves DATABASE_URL_MIGRATE on the dev one, so without
    # this the app wrote to one database and the suite read the other.
    runtime_database = make_url(str(resolved["DATABASE_URL"])).database
    resolved["DATABASE_URL_MIGRATE"] = (
        make_url(str(resolved["DATABASE_URL_MIGRATE"]))
        .set(database=runtime_database)
        .render_as_string(hide_password=False)
    )
    return resolved


@pytest.fixture(scope="session")
def security_settings() -> Iterator[Settings]:
    """Build settings whose runtime engine really points at the pooled DSN."""

    values = _settings_values()
    monkeypatch = pytest.MonkeyPatch()
    try:
        for name, value in values.items():
            monkeypatch.setenv(name, str(value))
        get_settings.cache_clear()
        get_engine.cache_clear()
        get_migrate_engine.cache_clear()
        yield get_settings()
    finally:
        get_settings.cache_clear()
        get_engine.cache_clear()
        get_migrate_engine.cache_clear()
        monkeypatch.undo()


@pytest.fixture(scope="session", autouse=True)
def _migrated_schema(security_settings: Settings) -> None:
    """Bring the target database to head before the sweep touches it."""

    admin_url = str(security_settings.DATABASE_URL_MIGRATE or security_settings.DATABASE_URL)
    asyncio.run(_ensure_database(admin_url))
    ensure_auth_member_stub(admin_url)
    config = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    with migrate_as(admin_url):
        command.upgrade(config, "head")


@pytest.fixture(scope="session")
def security_keypair() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


@pytest.fixture(scope="session")
def security_jwks_transport(
    security_keypair: Ed25519PrivateKey, security_settings: Settings
) -> httpx.MockTransport:
    public_key = security_keypair.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    jwk = {
        "kty": "OKP",
        "crv": "Ed25519",
        "x": _b64url(public_key),
        "use": "sig",
        "alg": "EdDSA",
        "kid": "fuzz-test-key",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) != security_settings.AUTH_JWKS_URL:
            return httpx.Response(404, request=request)
        return httpx.Response(200, json={"keys": [jwk]}, request=request)

    return httpx.MockTransport(handler)


def _sign(
    settings: Settings,
    keypair: Ed25519PrivateKey,
    *,
    org_id: str,
    role: str,
    user_id: str,
) -> dict[str, str]:
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "sub": user_id,
        "email": f"{user_id}@example.test",
        "name": "Fuzz Test User",
        "org_id": org_id,
        "org_role": "admin" if role == "admin" else "member",
        "is_operator": False,
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "iss": settings.AUTH_ISSUER,
    }
    if settings.AUTH_AUDIENCE is not None:
        claims["aud"] = settings.AUTH_AUDIENCE
    token = jwt.encode(claims, keypair, algorithm="EdDSA", headers={"kid": "fuzz-test-key"})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def security_app(
    security_settings: Settings, security_jwks_transport: httpx.MockTransport
) -> FastAPI:
    from app.main import create_app  # noqa: PLC0415

    application = create_app(security_settings)
    application.state.jwks_transport = security_jwks_transport
    return application


async def _some_id(session: AsyncSession, model: type[Any], tenant_id: uuid.UUID) -> uuid.UUID:
    row = await session.scalar(
        select(model.id).where(model.tenant_id == tenant_id).order_by(model.id).limit(1)
    )
    if row is None:
        raise RuntimeError(f"seed produced no {model.__tablename__} row for {tenant_id}")
    return cast("uuid.UUID", row)


async def _ensure_user_and_membership(
    session: AsyncSession, tenant_id: uuid.UUID, auth_user_id: str
) -> uuid.UUID:
    """Create the buyer the JWT for ``tenant_id`` claims to be, and its membership.

    The Harbor Fresh seed loads ledger data only, never an ``app_user`` or
    ``membership`` row (those are normally JIT-provisioned on a real request,
    see ``app/auth/principal.py::_resolve_principal``). Creating them here
    directly, matching the ``sub``/``org_id`` the fuzz JWTs carry, is simpler
    and just as real: the first HTTP request in the sweep would provision the
    same rows itself if they were missing.
    """

    user = AppUser(
        auth_user_id=auth_user_id,
        email=f"{auth_user_id}@example.test",
        name="Fuzz User",
    )
    session.add(user)
    await session.commit()
    async with with_tenant(session, tenant_id):
        session.add(Membership(tenant_id=tenant_id, user_id=user.id, role=Role.ADMIN))
    return user.id


async def _add_supplementary_rows(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, label: str
) -> None:
    """Create at least one row in tables the Harbor Fresh seed does not touch.

    ``PATH_PARAM_TABLE`` in the test module maps a path parameter to every one
    of these tables, so tenant B needs at least one real id in each for the
    sweep to actually probe those routes (issue 276: "For each operation and
    each of up to 5 tenant B ids for its table").
    """

    async with with_tenant(session, tenant_id):
        supplier_id = await _some_id(session, Supplier, tenant_id)
        document_id = await _some_id(session, Document, tenant_id)
        price_observation_id = await _some_id(session, PriceObservation, tenant_id)

        mapping = ImportMapping.new(
            tenant_id=tenant_id,
            name=f"fuzz-mapping-{label}",
            template=Template.INVOICE.value,
            column_map={"description": "description"},
            tax_convention=TaxConvention.EXCLUSIVE.value,
        )
        session.add(mapping)
        await session.flush()

        session.add(
            ImportRun.new(tenant_id=tenant_id, document_id=document_id, mapping_id=mapping.id)
        )

        session.add(
            Evidence.new(
                tenant_id=tenant_id,
                source_type=EvidenceSourceType.PRICE_OBSERVATION,
                source_id=price_observation_id,
                quoted_text="Harbor Fresh fuzz fixture observation",
            )
        )

        session.add(
            Opportunity.new(
                tenant_id=tenant_id,
                kind=OpportunityKind.CHEAPER_QUOTE,
                supplier_id=supplier_id,
                alternative_type="fuzz_fixture",
                alternative_id=uuid.uuid4(),
                confidence=OpportunityConfidence.PROBABLE,
                currency="USD",
                annual_volume=Decimal("1000"),
                dedupe_key=f"fuzz-opportunity-{label}",
                last_scanned_at=datetime.now(UTC),
            )
        )

        session.add(
            PurchaseRequest.new(
                tenant_id=tenant_id,
                requester_user_id=user_id,
                notes="fuzz fixture",
            )
        )

        session.add(
            PurchaseOrder.new(
                tenant_id=tenant_id,
                supplier_id=supplier_id,
                po_number=f"fuzz-po-{label}",
                ordered_at=datetime.now(UTC).date(),
                currency="USD",
                source_hash=hashlib.sha256(f"fuzz-po-{label}".encode()).hexdigest(),
            )
        )

        session.add(
            MailboxConnection.new(
                tenant_id=tenant_id,
                provider="google",
                grant_id=f"fuzz-grant-{label}",
                email_address=f"fuzz-{label}@example.test",
            )
        )

        session.add(
            AgentRun(
                tenant_id=tenant_id,
                kind="fuzz_fixture",
                model="test-model",
                prompt_name="fuzz_fixture",
                prompt_version="1",
                input_tokens=0,
                output_tokens=0,
                status="ok",
                duration_ms=0,
                request_id=f"fuzz-{label}",
            )
        )

        await enqueue(
            session,
            "fuzz_fixture_job",
            {"label": label},
            idempotency_key=f"fuzz-job-{tenant_id}",
            tenant_id=tenant_id,
        )

        await session.commit()


@pytest_asyncio.fixture(scope="session")
async def tenants_ab(
    security_settings: Settings, security_keypair: Ed25519PrivateKey
) -> AsyncIterator[TenantsAB]:
    """Seed two tenants and return their auth headers plus tenant B's own ids.

    ``{"A": (tenant_id, headers), "B": (tenant_id, headers, ids_by_table)}``,
    exactly the shape issue 276 specifies. Both tenants are seeded and torn
    down once for the whole module (never inside a request-scoped
    transaction) so every id stays valid across every probe.
    """

    suffix = uuid.uuid4().hex[:8]
    slug_a = f"fuzz-a-{suffix}"
    slug_b = f"fuzz-b-{suffix}"

    result_a = await seed_tenant(slug_a, env=security_settings.ENV)
    result_b = await seed_tenant(slug_b, env=security_settings.ENV)
    tenant_a, tenant_b = result_a.tenant, result_b.tenant

    auth_user_a = f"fuzz-user-a-{suffix}"
    auth_user_b = f"fuzz-user-b-{suffix}"

    engine = get_migrate_engine()
    async with AsyncSession(bind=engine, expire_on_commit=False) as session:
        user_a_id = await _ensure_user_and_membership(session, tenant_a.id, auth_user_a)
        user_b_id = await _ensure_user_and_membership(session, tenant_b.id, auth_user_b)

        await _add_supplementary_rows(session, tenant_a.id, user_a_id, "a")
        await _add_supplementary_rows(session, tenant_b.id, user_b_id, "b")

        headers_a = _sign(
            security_settings,
            security_keypair,
            org_id=tenant_a.auth_org_id,
            role="admin",
            user_id=auth_user_a,
        )
        headers_b = _sign(
            security_settings,
            security_keypair,
            org_id=tenant_b.auth_org_id,
            role="admin",
            user_id=auth_user_b,
        )
        ids_by_table = await harvest_ids(session, tenant_b.id)

    yield {
        "A": (tenant_a.id, headers_a),
        "B": (tenant_b.id, headers_b, ids_by_table),
    }
