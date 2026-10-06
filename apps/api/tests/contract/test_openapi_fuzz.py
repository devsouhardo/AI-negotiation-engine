"""Fuzz every documented API operation against a seeded test tenant."""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast
from uuid import UUID, uuid4

import pytest
import schemathesis
from app.db.engine import _async_database_url
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.main import app as contract_app
from app.middleware import limits
from app.models.price_observation import PriceObservation
from app.models.supplier import Supplier
from app.openapi_extras import declare_problem_details_responses
from app.seed.harbor_fresh import seed_tenant
from hypothesis import HealthCheck, settings
from hypothesis.database import DirectoryBasedExampleDatabase
from schemathesis.python.asgi import ASGIApp, ASGIClient, get_client
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Generator

    import httpx
    from app.config import Settings
    from app.models.tenant import Tenant
    from schemathesis.checks import CheckContext
    from schemathesis.core.transport import Response
    from schemathesis.schemas import BaseSchema

from schemathesis.specs.openapi.checks import (
    content_type_conformance,
    response_schema_conformance,
)

AUTHENTICATED_ROLES = ("admin", "buyer")
Role = Literal["admin", "buyer"]
EXCLUDED_OPERATIONS = [
    (
        "POST",
        "/testing/run-jobs",
        (
            "This non-production worker-drain helper executes queued jobs through the "
            "process-global engine, outside the per-example rollback session, and is "
            "absent from the production API."
        ),
    )
]
# Hypothesis disables its example database when CI enables derandomized runs.
_default_settings = settings.default
HYPOTHESIS_DATABASE = (
    None
    if _default_settings is not None and _default_settings.derandomize
    else DirectoryBasedExampleDatabase(Path(__file__).parent / "hypothesis_db")
)


declare_problem_details_responses(contract_app)


async def _allow_every_request(*args: object, **kwargs: object) -> tuple[bool, int]:
    return True, 0


def _load_schema(*, phases: list[str] | None = None) -> BaseSchema:
    # The load fetches /openapi.json through the app's middleware; the contract job
    # never migrates the limiter's table, so the limiter is skipped for it too.
    consume_token = limits._consume_token
    limits._consume_token = _allow_every_request
    try:
        loaded: BaseSchema = schemathesis.openapi.from_asgi("/openapi.json", contract_app)
    finally:
        limits._consume_token = consume_token
    if phases is not None:
        loaded.config.phases.update(phases=phases)
    for method, path, _reason in EXCLUDED_OPERATIONS:
        loaded = loaded.exclude(method=method, path=path)
    return loaded


# Authenticated roles get every phase: schema examples, the coverage phase's
# boundary and negative cases, then Hypothesis fuzzing. An anonymous request is
# rejected before routing whatever its parameters, so that role only needs one
# generated example per operation to prove the 401 envelope.
schema = _load_schema()
anonymous_schema = _load_schema(phases=["fuzzing"])


@schemathesis.hook
def before_call(
    context: schemathesis.HookContext, case: schemathesis.Case[Any], **kwargs: object
) -> None:
    """Sign generated inbound email bodies so the ingest route is fuzzed too."""

    del context, kwargs
    if case.method.upper() != "POST" or case.path != "/ingest/email":
        return
    body = case.body
    if not isinstance(body, dict):
        return
    raw = body.get("raw", b"")
    if isinstance(raw, str):
        raw_bytes = raw.encode("utf-8")
    elif isinstance(raw, bytes):
        raw_bytes = raw
    else:
        raw_bytes = b""
    body["recipient"] = contract_app.state.contract_ingest_recipient
    secret = contract_app.state.contract_ingest_secret.encode("utf-8")
    signature = hmac.new(secret, raw_bytes, hashlib.sha256).hexdigest()
    case.headers["X-Ingest-Signature"] = f"sha256={signature}"


async def _add_unmapped_observation(session: AsyncSession, tenant_id: UUID) -> None:
    """Imports land before item matching, so lists must render a row with no canonical item.

    The seed links every observation; without this row the fuzzer never saw the
    500 in #673.
    """

    async with with_tenant(session, tenant_id):
        supplier_id = await session.scalar(
            select(Supplier.id).where(Supplier.tenant_id == tenant_id).limit(1)
        )
        assert supplier_id is not None
        session.add(
            PriceObservation.new(
                tenant_id=tenant_id,
                canonical_item_id=None,
                supplier_id=supplier_id,
                source_type="csv",
                source_id=uuid4(),
                observed_at=datetime(2026, 9, 10, tzinfo=UTC),
                quoted_price=Decimal("48.00"),
                quoted_unit="box",
                currency="USD",
            )
        )


@pytest.fixture(scope="session")
async def seeded_contract_tenant(engine: AsyncEngine, settings: Settings) -> AsyncIterator[Tenant]:
    """Create one committed Harbor Fresh Foods tenant per test process for the fuzz run."""

    migrate_url = str(settings.DATABASE_URL_TEST_MIGRATE or settings.DATABASE_URL_TEST)
    migrate_engine = create_async_engine(_async_database_url(migrate_url), poolclass=NullPool)
    slug = f"contract-fuzz-{uuid4().hex[:12]}"
    try:
        async with AsyncSession(migrate_engine, expire_on_commit=False) as session:
            # Each pytest-xdist worker seeds its own tenant, but the FX rates the seed
            # loads are shared rows: seed one worker at a time.
            async with migrate_engine.connect() as lock:
                await lock.execute(text("SELECT pg_advisory_lock(292)"))
                result = await seed_tenant(slug, session=session)
            await _add_unmapped_observation(session, result.tenant.id)
            yield result.tenant
    finally:
        await migrate_engine.dispose()


def _rollback_per_request(
    engine: AsyncEngine,
) -> Callable[[], AsyncIterator[AsyncSession]]:
    async def get_rollback_session() -> AsyncIterator[AsyncSession]:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            session = AsyncSession(
                bind=connection,
                join_transaction_mode="create_savepoint",
                expire_on_commit=False,
            )
            try:
                yield session
            finally:
                await session.close()
                if transaction.is_active:
                    await transaction.rollback()

    return get_rollback_session


@pytest.fixture(scope="session")
def contract_engine(engine: AsyncEngine, settings: Settings) -> Generator[AsyncEngine, None, None]:
    """A pooled engine for the fuzzed app's requests.

    The shared ``engine`` fixture uses NullPool, which opened a new Postgres
    connection (and its SCRAM handshake) for each of the ~24,000 requests. Every
    request runs on Schemathesis's one process-wide ASGI portal loop, so pooled
    connections never cross event loops.
    """

    del engine  # migrations first
    pooled = create_async_engine(_async_database_url(str(settings.DATABASE_URL_TEST)), pool_size=4)
    yield pooled
    # The connections belong to the portal's loop; drop them without awaiting a close here.
    pooled.sync_engine.dispose(close=False)


@pytest.fixture
def contract_request_context(
    contract_engine: AsyncEngine,
    seeded_contract_tenant: Tenant,
    settings: Settings,
    jwks_transport: httpx.MockTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[None, None, None]:
    """Wire a per-request rollback session and the seeded tenant into the ASGI app."""

    # The fuzz sends thousands of requests a minute from one client and one
    # tenant, far past the token buckets, and a 429 never reaches a route.
    # The limiter itself is proven by tests/api/test_limits.py.
    monkeypatch.setattr(limits, "_consume_token", _allow_every_request)
    previous_dependency = contract_app.dependency_overrides.get(get_session)
    previous_transport = getattr(contract_app.state, "jwks_transport", None)
    contract_app.dependency_overrides[get_session] = _rollback_per_request(contract_engine)
    contract_app.state.jwks_transport = jwks_transport
    contract_app.state.contract_ingest_recipient = (
        f"in+{seeded_contract_tenant.ingest_key}@{settings.INBOUND_EMAIL_DOMAIN}"
    )
    contract_app.state.contract_ingest_secret = (
        settings.INBOUND_EMAIL_HMAC_SECRET.get_secret_value()
    )
    try:
        yield
    finally:
        contract_app.dependency_overrides.pop(get_session, None)
        if previous_dependency is not None:
            contract_app.dependency_overrides[get_session] = previous_dependency
        if previous_transport is not None:
            contract_app.state.jwks_transport = previous_transport


@pytest.fixture
def contract_client(contract_request_context: None) -> Generator[ASGIClient, None, None]:
    """Use Schemathesis's requests-compatible in-process ASGI client."""

    del contract_request_context
    with get_client(cast("ASGIApp", contract_app)) as test_client:
        yield test_client


def problem_details_on_4xx(
    context: CheckContext, response: Response, case: schemathesis.Case[Any]
) -> bool | None:
    """Require every client error to use the RFC 9457 envelope."""

    del context, case
    if not 400 <= response.status_code < 500:
        return None
    raw_content_type = response.headers.get("content-type", [""])
    header_value = (
        raw_content_type[0] if isinstance(raw_content_type, list) else str(raw_content_type)
    )
    content_type = header_value.split(";", maxsplit=1)[0].lower()
    assert content_type == "application/problem+json", response.text_lossy()
    try:
        payload = response.json()
    except ValueError as exc:
        raise AssertionError("4xx response body is not JSON") from exc
    assert isinstance(payload, dict), payload
    assert isinstance(payload.get("type"), str) and payload["type"], payload
    assert isinstance(payload.get("title"), str) and payload["title"], payload
    assert payload.get("status") == response.status_code, payload
    return None


def _call_and_validate(
    case: schemathesis.Case[Any], client: ASGIClient, headers: dict[str, str]
) -> None:
    checks: list[schemathesis.CheckFunction] = [
        cast("schemathesis.CheckFunction", schemathesis.checks.not_a_server_error),
        cast("schemathesis.CheckFunction", content_type_conformance),
        cast("schemathesis.CheckFunction", response_schema_conformance),
    ]
    case.call_and_validate(
        session=client,
        headers=headers,
        checks=checks,
        additional_checks=[problem_details_on_4xx],
    )


@pytest.mark.gate
@pytest.mark.parametrize("role", AUTHENTICATED_ROLES, ids=AUTHENTICATED_ROLES)
@schema.parametrize()
@settings(
    database=HYPOTHESIS_DATABASE,
    suppress_health_check=(HealthCheck.function_scoped_fixture,),
)
def test_operation(
    case: schemathesis.Case[Any],
    role: Role,
    contract_client: ASGIClient,
    seeded_contract_tenant: Tenant,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Check every generated request as an admin and as a buyer of the seeded tenant."""

    headers = auth_headers(
        seeded_contract_tenant.id,
        role,
        user_id=f"contract-{role}",
        org_id=seeded_contract_tenant.auth_org_id,
    )
    _call_and_validate(case, contract_client, headers)


@pytest.mark.gate
@anonymous_schema.parametrize()
@settings(
    max_examples=1,
    database=HYPOTHESIS_DATABASE,
    suppress_health_check=(HealthCheck.function_scoped_fixture,),
)
def test_operation_anonymous(case: schemathesis.Case[Any], contract_client: ASGIClient) -> None:
    """Every operation rejects a request without a token as 401 problem details."""

    _call_and_validate(case, contract_client, {})


@pytest.mark.gate
def test_every_operation_declares_4xx_schemas() -> None:
    """Every OpenAPI operation has problem details for all possible 4xx results."""

    document = contract_app.openapi()
    paths = document.get("paths", {})
    operations = [
        (path, method, operation)
        for path, path_item in paths.items()
        if isinstance(path_item, dict)
        for method, operation in path_item.items()
        if method.lower() in {"get", "post", "put", "patch", "delete", "options", "head"}
        and isinstance(operation, dict)
    ]
    assert operations
    for path, method, operation in operations:
        responses = operation.get("responses", {})
        assert "4XX" in responses, f"{method.upper()} {path} has no 4XX response"
        for status, response in responses.items():
            if status == "4XX" or (status.isdigit() and 400 <= int(status) < 500):
                content = response.get("content", {})
                media = content.get("application/problem+json", {})
                assert media.get("schema", {}).get("$ref") == (
                    "#/components/schemas/ProblemDetails"
                ), f"{method.upper()} {path} {status} is missing the problem schema"


def test_excluded_operations_have_explicit_reasons() -> None:
    """Any excluded route is present in OpenAPI and carries its specific reason."""

    paths = contract_app.openapi().get("paths", {})
    for method, path, reason in EXCLUDED_OPERATIONS:
        assert reason.strip(), f"{method} {path} is excluded without a reason"
        assert method.lower() in paths.get(path, {}), f"{method} {path} is not in OpenAPI"
