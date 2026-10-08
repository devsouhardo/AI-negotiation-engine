"""Fuzz every documented API operation against two test tenants.

One is the full Harbor Fresh seed. The other is built the way production builds a
customer: provisioned empty, then one CSV import through the API, so its items are
unmapped and nothing has a baseline (#672, #673). Path ids are drawn mostly from the
tenant's own rows, so handlers run past their 404 (#675).
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast
from uuid import UUID, uuid4

import httpx
import pytest
import schemathesis
from app.auth import principal
from app.config import get_settings
from app.db.engine import _async_database_url
from app.db.session import SessionLocal, get_session
from app.db.tenant import with_tenant
from app.integrations.storage import get_storage
from app.main import app as contract_app
from app.middleware import limits
from app.models.price_observation import PriceObservation
from app.models.supplier import Supplier
from app.openapi_extras import declare_problem_details_responses
from app.seed.harbor_fresh import seed_tenant
from app.services.import_tabular import run_import
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.database import DirectoryBasedExampleDatabase
from schemathesis.python.asgi import ASGIApp, ASGIClient, get_client
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool
from tests.conftest import auth_headers as signed_headers
from tests.conftest import jwks_mock_transport

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Generator

    from app.config import Settings
    from app.models.tenant import Tenant
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from schemathesis.checks import CheckContext
    from schemathesis.core.transport import Response
    from schemathesis.schemas import BaseSchema

from schemathesis.specs.openapi.checks import (
    content_type_conformance,
    response_schema_conformance,
)

Role = Literal["admin", "buyer"]
TenantKind = Literal["seeded", "imported"]
# A freshly imported tenant has few rows to reach, so one role covers it.
CALLERS: list[tuple[Role, TenantKind]] = [
    ("admin", "seeded"),
    ("buyer", "seeded"),
    ("admin", "imported"),
]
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

# The coverage phase only tests the bounds a schema declares. Extremes nobody declared
# (#608's 9999-12-31) need a strategy of their own.
schemathesis.openapi.format(
    "date",
    st.one_of(
        st.sampled_from([date.min.isoformat(), date.max.isoformat()]),
        st.dates().map(date.isoformat),
    ),
)
schemathesis.openapi.format(
    "date-time",
    st.one_of(
        st.sampled_from(["0001-01-01T00:00:00Z", "9999-12-31T23:59:59Z"]),
        st.datetimes(timezones=st.just(UTC)).map(datetime.isoformat),
    ),
)

# Path parameter name -> the table whose rows it names. /review/{item_id} names a
# review item, not a canonical item; see map_path_parameters.
PATH_PARAMETER_TABLES = {
    "approval_id": "approval",
    "catalog_item_id": "catalog_item",
    "constraint_id": "contract_constraint",
    "contract_id": "contract",
    "document_id": "document",
    "evidence_id": "evidence",
    "import_run_id": "import_run",
    "invoice_id": "invoice",
    "item_id": "canonical_item",
    "job_id": "job",
    "mailbox_id": "mailbox_connection",
    "mapping_id": "import_mapping",
    "negotiation_id": "negotiation",
    "observation_id": "price_observation",
    "opportunity_id": "opportunity",
    "order_id": "purchase_order",
    "pack_id": "item_pack",
    "quote_id": "supplier_quote",
    "request_id": "purchase_request",
    "rfq_id": "rfq",
    "run_id": "agent_run",
    "site_id": "site",
    "supplier_id": "supplier",
}
REVIEW_ITEM_TABLE = "review_item"
# Not row ids: an override's currency is any ISO code the FX table knows.
STATIC_PATH_VALUES = {"currency": ["EUR", "GBP", "USD"]}
LONG_STRING = "x" * 10_000


@dataclass(frozen=True)
class ContractTenant:
    """A committed tenant and, per table, ids of its rows to put in paths."""

    tenant: Tenant
    row_ids: dict[str, list[str]]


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


def _pick(value: object) -> int:
    """A stable number from a generated value, so a replayed example maps the same way."""

    return int.from_bytes(hashlib.sha256(repr(value).encode()).digest()[:8], "big")


@schemathesis.hook
def map_path_parameters(
    context: schemathesis.HookContext, path_parameters: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Point three in four generated ids at the tenant's own rows (#675).

    A random UUID 404s before the body is validated, so without this no handler past
    its lookup was ever fuzzed (#630). The fourth keeps the random id for the 404 path.
    """

    if not path_parameters:
        return path_parameters
    row_ids: dict[str, list[str]] = contract_app.state.contract_row_ids
    is_review = context.operation is not None and context.operation.path.startswith("/review/")
    mapped = dict(path_parameters)
    for name, value in path_parameters.items():
        pick = _pick(value)
        if name in STATIC_PATH_VALUES:
            candidates = STATIC_PATH_VALUES[name]
        else:
            table = REVIEW_ITEM_TABLE if is_review else PATH_PARAMETER_TABLES.get(name)
            candidates = row_ids.get(table, []) if table is not None else []
        if candidates and pick % 4:
            mapped[name] = candidates[pick % len(candidates)]
    return mapped


@schemathesis.hook
def map_body(context: schemathesis.HookContext, body: Any) -> Any:
    """Make one string field of one body in eight very long.

    A text column shorter than its request field fails in the database, not in
    validation, and the fuzzer's own strings are rarely long enough to show it.
    """

    del context
    if not isinstance(body, dict):
        return body
    strings = sorted(key for key, value in body.items() if isinstance(value, str))
    pick = _pick(body)
    if not strings or pick % 8:
        return body
    return {**body, strings[pick % len(strings)]: LONG_STRING}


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


async def _row_ids(session: AsyncSession, tenant_id: UUID) -> dict[str, list[str]]:
    """Up to 20 ids of the tenant's rows per path table."""

    row_ids: dict[str, list[str]] = {}
    async with with_tenant(session, tenant_id):
        for table in sorted({*PATH_PARAMETER_TABLES.values(), REVIEW_ITEM_TABLE}):
            result = await session.execute(
                text(f"SELECT id FROM {table} WHERE tenant_id = :tenant_id ORDER BY id LIMIT 20"),  # noqa: S608 -- table names are the constants above
                {"tenant_id": tenant_id},
            )
            row_ids[table] = [str(row_id) for row_id in result.scalars()]
    return row_ids


def _migrate_engine(settings: Settings) -> AsyncEngine:
    migrate_url = str(settings.DATABASE_URL_TEST_MIGRATE or settings.DATABASE_URL_TEST)
    return create_async_engine(_async_database_url(migrate_url), poolclass=NullPool)


async def _seed_one_at_a_time(
    engine: AsyncEngine, session: AsyncSession, slug: str, *, empty: bool
) -> Tenant:
    # Each pytest-xdist worker seeds its own tenants, but the FX rates the seed
    # loads are shared rows: seed one worker at a time.
    async with engine.connect() as lock:
        await lock.execute(text("SELECT pg_advisory_lock(292)"))
        result = await seed_tenant(slug, session=session, empty=empty)
    return result.tenant


@pytest.fixture(scope="session")
async def seeded_contract_tenant(
    engine: AsyncEngine, settings: Settings
) -> AsyncIterator[ContractTenant]:
    """Create one committed Harbor Fresh Foods tenant per test process for the fuzz run."""

    del engine  # migrations first
    migrate_engine = _migrate_engine(settings)
    try:
        async with AsyncSession(migrate_engine, expire_on_commit=False) as session:
            tenant = await _seed_one_at_a_time(
                migrate_engine, session, f"contract-fuzz-{uuid4().hex[:12]}", empty=False
            )
            await _add_unmapped_observation(session, tenant.id)
            yield ContractTenant(tenant, await _row_ids(session, tenant.id))
    finally:
        await migrate_engine.dispose()


IMPORT_CSV = Path(__file__).parents[1] / "fixtures" / "tabular" / "import_netsuite_po.csv"
IMPORT_COLUMN_MAP = {
    "po_number": "PO Number",
    "ordered_at": "Order Date",
    "supplier_name": "Vendor",
    "supplier_sku": "Vendor SKU",
    "description": "Description",
    "quantity": "Qty",
    "unit_price": "Rate",
    "currency": "Currency",
}


async def _import_through_api(
    app_engine: AsyncEngine, tenant: Tenant, transport: httpx.MockTransport
) -> None:
    """Upload, map and start one PO import as the tenant's admin, then run its job."""

    async def committed_session() -> AsyncIterator[AsyncSession]:
        async with SessionLocal(bind=app_engine) as session:
            yield session

    async def role_from_claims(session: AsyncSession, claims: Any) -> Any:
        del session
        return principal._role_from_claims(claims)

    data = IMPORT_CSV.read_bytes()
    key = f"t/{tenant.id}/doc/{uuid4()}/{IMPORT_CSV.name}"
    get_storage(get_settings()).put_bytes(key, data, "text/csv")
    headers = signed_headers(
        tenant.id, "admin", user_id="contract-import-admin", org_id=tenant.auth_org_id
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(limits, "_consume_token", _allow_every_request)
        patch.setattr(principal, "_auth_member_role", role_from_claims)
        patch.setitem(contract_app.dependency_overrides, get_session, committed_session)
        patch.setattr(contract_app.state, "jwks_transport", transport, raising=False)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=contract_app), base_url="http://contract.test"
        ) as client:
            document = await client.post(
                "/documents",
                headers=headers,
                json={"storage_key": key, "filename": IMPORT_CSV.name},
            )
            assert document.status_code == 201, document.text
            mapping = await client.post(
                "/import-mappings",
                headers=headers,
                json={
                    "name": "PO export",
                    "template": "po",
                    "column_map": IMPORT_COLUMN_MAP,
                    "tax_convention": "exclusive",
                },
            )
            assert mapping.status_code == 201, mapping.text
            run = await client.post(
                "/imports",
                headers=headers,
                json={"document_id": document.json()["id"], "mapping_id": mapping.json()["id"]},
            )
            assert run.status_code == 202, run.text
    # The worker's import_tabular job; the matching job it queues is left queued.
    async with SessionLocal(bind=app_engine) as session, with_tenant(session, tenant.id):
        summary = await run_import(session, UUID(run.json()["id"]))
    assert summary.inserted > 0, summary


@pytest.fixture(scope="session")
async def imported_contract_tenant(
    engine: AsyncEngine, settings: Settings, test_keypair: Ed25519PrivateKey
) -> AsyncIterator[ContractTenant]:
    """A tenant provisioned empty, then given one CSV import through the API."""

    del engine  # migrations first
    migrate_engine = _migrate_engine(settings)
    app_engine = create_async_engine(
        _async_database_url(str(settings.DATABASE_URL_TEST)), poolclass=NullPool
    )
    try:
        async with AsyncSession(migrate_engine, expire_on_commit=False) as session:
            tenant = await _seed_one_at_a_time(
                migrate_engine, session, f"contract-import-{uuid4().hex[:12]}", empty=True
            )
            await _import_through_api(
                app_engine, tenant, jwks_mock_transport(settings, test_keypair)
            )
            yield ContractTenant(tenant, await _row_ids(session, tenant.id))
    finally:
        await app_engine.dispose()
        await migrate_engine.dispose()


@pytest.fixture
def tenant_kind() -> TenantKind:
    """The tenant a test fuzzes when it does not parametrize one."""

    return "seeded"


@pytest.fixture
def contract_tenant(request: pytest.FixtureRequest, tenant_kind: TenantKind) -> ContractTenant:
    tenant: ContractTenant = request.getfixturevalue(f"{tenant_kind}_contract_tenant")
    return tenant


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
    contract_tenant: ContractTenant,
    settings: Settings,
    jwks_transport: httpx.MockTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[None, None, None]:
    """Wire a per-request rollback session and the fuzzed tenant into the ASGI app."""

    # The fuzz sends thousands of requests a minute from one client and one
    # tenant, far past the token buckets, and a 429 never reaches a route.
    # The limiter itself is proven by tests/api/test_limits.py.
    monkeypatch.setattr(limits, "_consume_token", _allow_every_request)
    previous_dependency = contract_app.dependency_overrides.get(get_session)
    previous_transport = getattr(contract_app.state, "jwks_transport", None)
    contract_app.dependency_overrides[get_session] = _rollback_per_request(contract_engine)
    contract_app.state.jwks_transport = jwks_transport
    contract_app.state.contract_row_ids = contract_tenant.row_ids
    contract_app.state.contract_ingest_recipient = (
        f"in+{contract_tenant.tenant.ingest_key}@{settings.INBOUND_EMAIL_DOMAIN}"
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


def no_server_error_but_the_model(
    context: CheckContext, response: Response, case: schemathesis.Case[Any]
) -> bool | None:
    """Any 5xx fails except a 503 ``model_unavailable``: no model answers this fuzz.

    Generated inputs have no recorded cassette, so every model call fails here the
    way a real outage would, and the API must say so as a typed 503 (#675).
    """

    if response.status_code == 503:
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("type") == "model_unavailable":
            return None
    not_a_server_error = cast("schemathesis.CheckFunction", schemathesis.checks.not_a_server_error)
    return not_a_server_error(context, response, case)


def _call_and_validate(
    case: schemathesis.Case[Any], client: ASGIClient, headers: dict[str, str]
) -> None:
    checks: list[schemathesis.CheckFunction] = [
        cast("schemathesis.CheckFunction", no_server_error_but_the_model),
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
@pytest.mark.parametrize(
    ("role", "tenant_kind"), CALLERS, ids=[f"{role}-{kind}" for role, kind in CALLERS]
)
@schema.parametrize()
@settings(
    database=HYPOTHESIS_DATABASE,
    suppress_health_check=(HealthCheck.function_scoped_fixture,),
)
def test_operation(
    case: schemathesis.Case[Any],
    role: Role,
    contract_client: ASGIClient,
    contract_tenant: ContractTenant,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Check every generated request as each caller in CALLERS."""

    headers = auth_headers(
        contract_tenant.tenant.id,
        role,
        user_id=f"contract-{role}",
        org_id=contract_tenant.tenant.auth_org_id,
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


@pytest.mark.gate
def test_every_path_parameter_draws_seeded_rows() -> None:
    """A new path parameter needs a table here, or the fuzzer only ever sends it random ids."""

    known = set(PATH_PARAMETER_TABLES) | set(STATIC_PATH_VALUES)
    unmapped = {
        f"{method.upper()} {path}: {parameter['name']}"
        for path, path_item in contract_app.openapi().get("paths", {}).items()
        for method, operation in path_item.items()
        if isinstance(operation, dict)
        for parameter in operation.get("parameters", [])
        if parameter.get("in") == "path" and parameter["name"] not in known
    }
    assert not unmapped, sorted(unmapped)


def test_excluded_operations_have_explicit_reasons() -> None:
    """Any excluded route is present in OpenAPI and carries its specific reason."""

    paths = contract_app.openapi().get("paths", {})
    for method, path, reason in EXCLUDED_OPERATIONS:
        assert reason.strip(), f"{method} {path} is excluded without a reason"
        assert method.lower() in paths.get(path, {}), f"{method} {path} is not in OpenAPI"
