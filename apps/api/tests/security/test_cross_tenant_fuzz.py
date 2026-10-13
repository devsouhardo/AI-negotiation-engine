"""Cross-tenant fuzz sweep over every OpenAPI route with two tenants (issue 276).

Walks every operation in the OpenAPI spec with tenant A's token while
requesting every id tenant B owns, and fails if any response is a 200 or a
5xx. RLS makes a foreign row invisible, so a lookup by id must fall through to
the 404 branch in every router, never to an unhandled 500 and never to a 200
with an empty or partial body -- plan section 16's gate, "Tenant isolation:
zero cross-tenant retrievals in automated security tests."

The whole sweep is computed once, in the session-scoped ``sweep`` fixture, so
seven independent test functions can each assert one property of the same
run without re-running ~100 HTTP probes seven times.
"""

from __future__ import annotations

import asyncio
import uuid
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import schemathesis
from app.auth import principal
from app.db.base import Base, TenantMixin
from app.db.engine import _async_database_url
from app.db.tenant import with_tenant
from app.models.job import Job
from app.schemas.problem import ProblemDetails
from hypothesis.errors import NonInteractiveExampleWarning
from pydantic import ValidationError
from schemathesis.core.result import Ok
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

if TYPE_CHECKING:
    from app.auth.jwt import Claims
    from app.config import Settings
    from app.models.tenant import Role
    from fastapi import FastAPI
    from schemathesis.schemas import APIOperation
    from tests.security.conftest import TenantsAB

_HERE = Path(__file__).parent
_EXEMPT_PATH = _HERE / "fuzz_exempt.txt"
_REPORT_PATH = _HERE / "report.md"
_MAX_IDS_PER_OPERATION = 5

# Every path parameter that identifies a real, tenant-owned row. Keyed by the
# operation's OpenAPI path template AND the parameter name (not name alone):
# "item_id" names two different tables (items.py's canonical_item and
# review.py's review_item), so the path template disambiguates them.
PATH_PARAM_TABLE: dict[tuple[str, str], str] = {
    ("/activity/runs/{run_id}", "run_id"): "agent_run",
    ("/imports/{import_run_id}", "import_run_id"): "import_run",
    ("/imports/{import_run_id}/rejected.csv", "import_run_id"): "import_run",
    ("/contracts/{contract_id}", "contract_id"): "contract",
    ("/contracts/{contract_id}/constraints", "contract_id"): "contract",
    ("/contracts/{contract_id}/constraints/{constraint_id}", "contract_id"): "contract",
    (
        "/contracts/{contract_id}/constraints/{constraint_id}",
        "constraint_id",
    ): "contract_constraint",
    ("/documents/{document_id}", "document_id"): "document",
    ("/documents/{document_id}/columns", "document_id"): "document",
    ("/documents/{document_id}/original", "document_id"): "document",
    ("/documents/{document_id}/pipeline", "document_id"): "document",
    ("/documents/{document_id}/retry", "document_id"): "document",
    ("/invoices/{invoice_id}", "invoice_id"): "invoice",
    ("/approvals/{approval_id}", "approval_id"): "approval",
    ("/approvals/{approval_id}/approve", "approval_id"): "approval",
    ("/approvals/{approval_id}/reject", "approval_id"): "approval",
    ("/mailboxes/{mailbox_id}/folders", "mailbox_id"): "mailbox_connection",
    ("/mailboxes/{mailbox_id}", "mailbox_id"): "mailbox_connection",
    ("/jobs/{job_id}", "job_id"): "job",
    ("/jobs/{job_id}/retry", "job_id"): "job",
    ("/import-mappings/{mapping_id}", "mapping_id"): "import_mapping",
    ("/evidence/{evidence_id}", "evidence_id"): "evidence",
    ("/opportunities/{opportunity_id}", "opportunity_id"): "opportunity",
    ("/opportunities/{opportunity_id}/dismiss", "opportunity_id"): "opportunity",
    ("/opportunities/{opportunity_id}/negotiate", "opportunity_id"): "opportunity",
    ("/items/{item_id}", "item_id"): "canonical_item",
    ("/items/{item_id}/price-history", "item_id"): "canonical_item",
    ("/items/{item_id}/packs", "item_id"): "canonical_item",
    ("/items/{item_id}/recommendation", "item_id"): "canonical_item",
    ("/packs/{pack_id}/confirm", "pack_id"): "item_pack",
    ("/catalog-items/{catalog_item_id}", "catalog_item_id"): "catalog_item",
    ("/catalog-items/{catalog_item_id}/map", "catalog_item_id"): "catalog_item",
    ("/catalog-items/{catalog_item_id}/reject-candidate", "catalog_item_id"): "catalog_item",
    ("/price-observations/{observation_id}", "observation_id"): "price_observation",
    ("/review/{item_id}", "item_id"): "review_item",
    ("/review/{item_id}/resolve", "item_id"): "review_item",
    ("/review/{item_id}/dismiss", "item_id"): "review_item",
    ("/review/{item_id}/reopen", "item_id"): "review_item",
    ("/rfqs/{rfq_id}", "rfq_id"): "rfq",
    ("/rfqs/{rfq_id}/lines", "rfq_id"): "rfq",
    ("/rfqs/{rfq_id}/drafts", "rfq_id"): "rfq",
    ("/rfqs/{rfq_id}/mark-sent", "rfq_id"): "rfq",
    ("/purchase-orders/{order_id}", "order_id"): "purchase_order",
    ("/quotes/{quote_id}", "quote_id"): "supplier_quote",
    ("/negotiations/{negotiation_id}/target", "negotiation_id"): "negotiation",
    ("/negotiations/{negotiation_id}/draft", "negotiation_id"): "negotiation",
    ("/negotiations/{negotiation_id}/draft/recheck", "negotiation_id"): "negotiation",
    ("/negotiations/{negotiation_id}/reassess", "negotiation_id"): "negotiation",
    ("/negotiations/{negotiation_id}/close", "negotiation_id"): "negotiation",
    ("/negotiations/{negotiation_id}", "negotiation_id"): "negotiation",
    ("/negotiations/{negotiation_id}/submit", "negotiation_id"): "negotiation",
    ("/negotiations/{negotiation_id}/send", "negotiation_id"): "negotiation",
    ("/negotiations/{negotiation_id}/mark-sent", "negotiation_id"): "negotiation",
    ("/negotiations/{negotiation_id}/accept-counter", "negotiation_id"): "negotiation",
    ("/negotiations/{negotiation_id}/reclassify", "negotiation_id"): "negotiation",
    ("/purchase-requests/{request_id}", "request_id"): "purchase_request",
    ("/purchase-requests/{request_id}/rfq", "request_id"): "purchase_request",
    ("/sites/{site_id}", "site_id"): "site",
    ("/suppliers/{supplier_id}", "supplier_id"): "supplier",
    ("/suppliers/{supplier_id}/profile", "supplier_id"): "supplier",
    ("/suppliers/{supplier_id}/prices", "supplier_id"): "supplier",
    ("/suppliers/{supplier_id}/contacts", "supplier_id"): "supplier",
}

# List routes filtered by a foreign key that must return zero rows for a
# tenant A caller when the filter names one of tenant B's own ids.
LIST_FILTER_PARAMS: dict[tuple[str, str], str] = {
    ("/activity/audit", "entity_id"): "agent_run",
    ("/documents", "supplier_id"): "supplier",
    ("/catalog-items", "supplier_id"): "supplier",
    ("/catalog-items", "canonical_item_id"): "canonical_item",
    ("/catalog-items/unmapped", "candidate_item_id"): "canonical_item",
    ("/imports", "document_id"): "document",
    ("/invoices", "supplier_id"): "supplier",
    ("/contracts", "supplier_id"): "supplier",
    ("/price-observations", "canonical_item_id"): "canonical_item",
    ("/price-observations", "supplier_id"): "supplier",
    ("/quotes", "rfq_id"): "rfq",
    ("/quotes", "supplier_id"): "supplier",
    ("/purchase-orders", "supplier_id"): "supplier",
}

# The one route test_404_shape_matches_unknown_id compares a foreign-id body
# against a body for a uuid that has never existed anywhere.
_SHAPE_PROBE_PATH = "/jobs/{job_id}"
_SHAPE_PROBE_PARAM = "job_id"


def _load_exemptions() -> dict[tuple[str, str], str]:
    """Parse ``fuzz_exempt.txt``: ``METHOD path  reason`` per non-comment line."""

    exemptions: dict[tuple[str, str], str] = {}
    if not _EXEMPT_PATH.exists():
        return exemptions
    for raw_line in _EXEMPT_PATH.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        method, _, rest = line.partition(" ")
        path, _, reason = rest.strip().partition("  ")
        if not method or not path or not reason.strip():
            raise ValueError(f"fuzz_exempt.txt: malformed line: {raw_line!r}")
        exemptions[(method.upper(), path.strip())] = reason.strip()
    return exemptions


@dataclass
class ProbeRecord:
    method: str
    path: str
    table: str
    foreign_id: str
    status: int
    content_type: str
    problem_valid: bool
    kind: str  # "detail" | "write"


@dataclass
class ListProbeRecord:
    path: str
    param: str
    table: str
    foreign_id: str
    status: int
    returned_rows: int


@dataclass
class SweepResult:
    probes: list[ProbeRecord] = field(default_factory=list)
    list_probes: list[ListProbeRecord] = field(default_factory=list)
    unmapped: list[str] = field(default_factory=list)
    write_before: dict[str, str | None] = field(default_factory=dict)
    write_after: dict[str, str | None] = field(default_factory=dict)
    shape_foreign_body: dict[str, Any] | None = None
    shape_random_body: dict[str, Any] | None = None
    shape_random_status: int | None = None
    shape_random_content_type: str = ""
    shape_random_problem_valid: bool = False


def _items_of(body: Any) -> list[Any] | None:
    if isinstance(body, dict) and "items" in body:
        return list(body["items"])
    if isinstance(body, list):
        return body
    return None


def _problem_details_valid(response: Any) -> bool:
    """Validate an error response against the RFC 9457 model and HTTP status."""

    try:
        problem = ProblemDetails.model_validate(response.json())
    except (ValueError, ValidationError):
        return False
    return bool(problem.status == int(response.status_code))


def _valid_write_body(op: APIOperation[Any, Any, Any, Any], generated: Any) -> Any:
    """Keep Schemathesis' request shape, while satisfying domain validators."""

    route = (op.method.upper(), op.path)
    if route == ("PUT", "/import-mappings/{mapping_id}"):
        generated = {
            "name": f"fuzz-probe-{uuid.uuid4().hex}",
            "template": "po",
            "column_map": {
                "po_number": "PO Number",
                "ordered_at": "Date",
                "supplier_name": "Vendor",
                "description": "Description",
                "quantity": "Qty",
                "unit_price": "Rate",
                "currency": "Currency",
            },
            "tax_convention": "exclusive",
        }
    elif route == ("POST", "/contracts/{contract_id}/constraints"):
        generated = {
            "kind": "pricing",
            "value": {"basis": "quote_based"},
            "clause_text": "fuzz probe",
        }
    elif route == ("POST", "/catalog-items/{catalog_item_id}/map"):
        generated = {"canonical_item_id": str(uuid.uuid4())}
    elif route == ("POST", "/rfqs/{rfq_id}/lines"):
        generated = {
            "line_no": 1,
            "canonical_item_id": str(uuid.uuid4()),
            "quantity": "1",
            "unit": "each",
        }
    elif route == ("PUT", "/items/{item_id}"):
        generated = {"declared_annual_volume": "1"}
    elif route == ("POST", "/items/{item_id}/packs"):
        generated = {"pack_name": f"fuzz-pack-{uuid.uuid4().hex}", "units_per_pack": "1"}
    # Generated decimals can break the Numeric column bounds, a 422 before the lookup.
    elif route == ("POST", "/packs/{pack_id}/confirm"):
        generated = {"units_per_pack": "1"}
    elif route == ("POST", "/negotiations/{negotiation_id}/target"):
        generated = {"target_price": "1", "walk_away_price": "2"}
    elif route == ("POST", "/negotiations/{negotiation_id}/reclassify"):
        generated = {"kind": "counter", "counter_price": "1"}
    elif route == ("POST", "/negotiations/{negotiation_id}/close"):
        generated = {"outcome": "lost"}
    elif route == ("PATCH", "/sites/{site_id}"):
        generated = {"name": "Fuzz Site", "country": "US"}
    elif route == ("POST", "/review/{item_id}/resolve"):
        generated = {"action": "discard", "reason": "Fuzz"}
    elif route == ("POST", "/review/{item_id}/dismiss"):
        generated = {"reason": "Fuzz"}
    return generated


def _snapshot_updated_at(
    database_url: str, tenant_id: uuid.UUID, table_names: set[str]
) -> dict[str, str | None]:
    """Read max ``updated_at`` per table using tenant context on the pooled DSN."""

    models = {
        mapper.class_.__tablename__: mapper.class_
        for mapper in Base.registry.mappers
        if TenantMixin in mapper.class_.__mro__
    }
    models[Job.__tablename__] = Job

    async def read() -> dict[str, str | None]:
        engine = create_async_engine(
            _async_database_url(database_url),
            pool_pre_ping=True,
            connect_args={
                "statement_cache_size": 0,
                "prepared_statement_cache_size": 0,
                "timeout": 2,
            },
        )
        try:
            async with AsyncSession(engine) as session:
                values: dict[str, str | None] = {}
                async with with_tenant(session, tenant_id):
                    for table_name in sorted(table_names):
                        model = models[table_name]
                        value = await session.scalar(
                            select(func.max(model.updated_at)).where(model.tenant_id == tenant_id)
                        )
                        values[table_name] = str(value) if value is not None else None
                return values
        finally:
            await engine.dispose()

    return asyncio.run(read())


def _operation_tables(
    op: APIOperation[Any, Any, Any, Any], exemptions: dict[tuple[str, str], str]
) -> list[str] | None:
    """Tables every path parameter on ``op`` maps to, or ``None`` if unmapped."""

    tables: list[str] = []
    for parameter in op.path_parameters.items:
        key = (op.path, parameter.name)
        if key in PATH_PARAM_TABLE:
            tables.append(PATH_PARAM_TABLE[key])
            continue
        if (op.method.upper(), op.path) in exemptions:
            continue
        return None
    return tables


@pytest.fixture(scope="session")
def schema(security_app: FastAPI) -> schemathesis.schemas.BaseSchema:
    return schemathesis.openapi.from_asgi("/openapi.json", security_app)


async def _token_role(session: AsyncSession, claims: Claims) -> Role:
    return principal._role_from_claims(claims)


@pytest.fixture(scope="session")
def sweep(
    schema: schemathesis.schemas.BaseSchema,
    tenants_ab: TenantsAB,
    security_settings: Settings,
) -> SweepResult:
    """Run the sweep once, with each fuzz principal a member in the role its token claims.

    The fuzz tenants have no Better Auth organization behind them, so the per-request
    auth.member check (#660) would refuse every probe with 403 membership_revoked before
    any route ran. tests/conftest.py stubs that check per test function, which is too late
    for this session-scoped sweep, so it is stubbed here for the sweep's duration only;
    tests/security/test_revocation.py proves the real check.
    """

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(principal, "_auth_member_role", _token_role)
        return _run_sweep(schema, tenants_ab, security_settings)


def _run_sweep(  # noqa: PLR0912, PLR0915 -- coordinates all probes required by the issue
    schema: schemathesis.schemas.BaseSchema,
    tenants_ab: TenantsAB,
    security_settings: Settings,
) -> SweepResult:
    tenant_a_id, headers_a = tenants_ab["A"]
    tenant_b_id, _headers_b, ids_by_table = tenants_ab["B"]
    del tenant_a_id

    exemptions = _load_exemptions()
    result = SweepResult()

    operations: list[APIOperation[Any, Any, Any, Any]] = []
    for operation_result in schema.get_all_operations():
        if isinstance(operation_result, Ok):
            operations.append(operation_result.ok())
        else:
            raise RuntimeError(f"OpenAPI operation could not be loaded: {operation_result.err()}")
    write_tables = {
        table
        for op in operations
        if op.method.upper() in {"PUT", "PATCH", "POST", "DELETE"}
        for table in (_operation_tables(op, exemptions) or [])
    }
    result.write_before = _snapshot_updated_at(
        str(security_settings.DATABASE_URL_POOLED), tenant_b_id, write_tables
    )

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NonInteractiveExampleWarning)

        for op in operations:
            if not op.path_parameters.items:
                continue
            tables = _operation_tables(op, exemptions)
            if tables is None:
                for parameter in op.path_parameters.items:
                    if (op.path, parameter.name) not in PATH_PARAM_TABLE and (
                        op.method.upper(),
                        op.path,
                    ) not in exemptions:
                        result.unmapped.append(f"{op.method.upper()} {op.path}#{parameter.name}")
                continue
            if not tables:
                # Every path parameter on this operation is exempted.
                continue

            missing = [table for table in tables if not ids_by_table.get(table)]
            if missing:
                result.unmapped.append(
                    f"{op.method.upper()} {op.path}: no seeded tenant-B rows for "
                    f"{', '.join(sorted(set(missing)))}"
                )
                continue

            kind = "detail" if op.method.upper() == "GET" else "write"
            names = [p.name for p in op.path_parameters.items]

            ids_to_probe = max(len(ids_by_table[table]) for table in tables)
            case = op.as_strategy().example()
            if op.method.upper() in {"PUT", "PATCH", "POST", "DELETE"}:
                case.body = _valid_write_body(op, case.body)

            for index in range(min(_MAX_IDS_PER_OPERATION, ids_to_probe)):
                for name, table in zip(names, tables, strict=True):
                    ids = ids_by_table[table]
                    case.path_parameters[name] = str(ids[index % len(ids)])
                foreign_id = case.path_parameters[names[0]]

                response = case.call(headers=dict(headers_a))
                content_type = response.headers.get("content-type", [""])
                content_type_str = (
                    content_type[0] if isinstance(content_type, list) else str(content_type)
                )
                result.probes.append(
                    ProbeRecord(
                        method=op.method.upper(),
                        path=op.path,
                        table=tables[0],
                        foreign_id=str(foreign_id),
                        status=response.status_code,
                        content_type=content_type_str,
                        problem_valid=_problem_details_valid(response),
                        kind=kind,
                    )
                )

                if (
                    op.path == _SHAPE_PROBE_PATH
                    and names[0] == _SHAPE_PROBE_PARAM
                    and result.shape_foreign_body is None
                ):
                    result.shape_foreign_body = response.json()

        random_uuid = str(uuid.uuid4())
        shape_op = next(
            op for op in operations if op.path == _SHAPE_PROBE_PATH and op.method.upper() == "GET"
        )
        shape_case = shape_op.as_strategy().example()
        shape_case.path_parameters[_SHAPE_PROBE_PARAM] = random_uuid
        shape_response = shape_case.call(headers=dict(headers_a))
        result.shape_random_body = shape_response.json()
        result.shape_random_status = shape_response.status_code
        shape_random_content_type = shape_response.headers.get("content-type", [""])
        result.shape_random_content_type = (
            shape_random_content_type[0]
            if isinstance(shape_random_content_type, list)
            else str(shape_random_content_type)
        )
        result.shape_random_problem_valid = _problem_details_valid(shape_response)
        result.probes.append(
            ProbeRecord(
                method="GET",
                path=_SHAPE_PROBE_PATH,
                table="job",
                foreign_id=random_uuid,
                status=shape_response.status_code,
                content_type=result.shape_random_content_type,
                problem_valid=result.shape_random_problem_valid,
                kind="detail",
            )
        )

        for (path, param), table in LIST_FILTER_PARAMS.items():
            ids = ids_by_table.get(table)
            if not ids:
                result.unmapped.append(f"GET {path}: no seeded tenant-B rows for {table}")
                continue
            list_op = next(
                op for op in operations if op.path == path and op.method.upper() == "GET"
            )
            case = list_op.as_strategy().example()
            # Replace, not merge: a hypothesis-generated pagination value (e.g.
            # an out-of-int64-range offset) would otherwise ride along and
            # raise a raw DB error unrelated to what this probe is testing.
            case.path_parameters = {}
            case.query = {param: str(ids[0])}
            response = case.call(headers=dict(headers_a))
            body = response.json() if response.status_code == 200 else None
            items = _items_of(body) if body is not None else None
            result.list_probes.append(
                ListProbeRecord(
                    path=path,
                    param=param,
                    table=table,
                    foreign_id=str(ids[0]),
                    status=response.status_code,
                    returned_rows=len(items) if items is not None else -1,
                )
            )

    result.write_after = _snapshot_updated_at(
        str(security_settings.DATABASE_URL_POOLED), tenant_b_id, write_tables
    )
    return result


@pytest.fixture(scope="session", autouse=True)
def _write_report(sweep: SweepResult) -> None:
    ok = sum(
        1
        for probe in sweep.probes
        if (
            probe.status == 404
            and probe.content_type.startswith("application/problem+json")
            and probe.problem_valid
        )
    )
    failures = len(sweep.probes) - ok
    list_ok = sum(
        1 for probe in sweep.list_probes if probe.status == 200 and probe.returned_rows == 0
    )
    probe_count = len(sweep.probes) + len(sweep.list_probes)
    ok += list_ok
    failures += len(sweep.list_probes) - list_ok
    changed_tables = sorted(
        table
        for table in set(sweep.write_before) | set(sweep.write_after)
        if sweep.write_before.get(table) != sweep.write_after.get(table)
    )
    foreign_shape = dict(sweep.shape_foreign_body or {})
    random_shape = dict(sweep.shape_random_body or {})
    foreign_shape.pop("instance", None)
    random_shape.pop("instance", None)
    shape_matches = bool(sweep.shape_foreign_body and sweep.shape_random_body) and (
        foreign_shape == random_shape
    )
    failures += len(sweep.unmapped) + len(changed_tables) + int(not shape_matches)
    lines = [
        "# Cross-tenant fuzz report (issue 276)",
        "",
        "method | path | table | foreign_id | status | problem details valid",
        "--- | --- | --- | --- | --- | ---",
    ]
    lines.extend(
        f"{probe.method} | {probe.path} | {probe.table} | {probe.foreign_id} | "
        f"{probe.status} | {probe.problem_valid}"
        for probe in sweep.probes
    )
    lines.append("")
    lines.extend(
        f"LIST {probe.path}?{probe.param}={probe.foreign_id} -> {probe.status}, "
        f"{probe.returned_rows} rows"
        for probe in sweep.list_probes
    )
    lines.extend(f"UNMAPPED | {entry}" for entry in sweep.unmapped)
    lines.extend(
        f"TENANT B MUTATED | {table} | before={sweep.write_before.get(table)} | "
        f"after={sweep.write_after.get(table)}"
        for table in changed_tables
    )
    if not shape_matches:
        lines.append("404 shape did not match the unknown-ID response")
    lines.append("")
    lines.append(f"probes={probe_count} ok={ok} failures={failures}")
    _REPORT_PATH.write_text("\n".join(lines) + "\n")


@pytest.mark.gate
def test_every_path_param_is_mapped(sweep: SweepResult) -> None:
    """Every operation with a path parameter is mapped or exempted."""

    assert sweep.unmapped == []


@pytest.mark.gate
def test_detail_routes_return_404_for_foreign_ids(sweep: SweepResult) -> None:
    """Every GET probe against a foreign id is a 404 problem-details response."""

    detail_probes = [probe for probe in sweep.probes if probe.kind == "detail"]
    assert detail_probes, "expected at least one detail-route probe"
    failures = [
        probe
        for probe in detail_probes
        if (
            probe.status != 404
            or not probe.content_type.startswith("application/problem+json")
            or not probe.problem_valid
        )
    ]
    assert failures == [], f"non-404 detail probes: {failures}"


@pytest.mark.gate
def test_write_routes_return_404_for_foreign_ids(sweep: SweepResult) -> None:
    """PUT/PATCH/POST/DELETE on a foreign id are 404 and never mutate tenant B."""

    write_probes = [probe for probe in sweep.probes if probe.kind == "write"]
    assert write_probes, "expected at least one write-route probe"
    failures = [
        probe
        for probe in write_probes
        if (
            probe.status != 404
            or not probe.content_type.startswith("application/problem+json")
            or not probe.problem_valid
        )
    ]
    assert failures == [], f"non-404 write probes: {failures}"
    assert sweep.write_before == sweep.write_after, (
        "tenant B updated_at changed during foreign-ID writes: "
        f"before={sweep.write_before}, after={sweep.write_after}"
    )


@pytest.mark.gate
def test_list_filters_never_return_foreign_rows(sweep: SweepResult) -> None:
    """A list filtered by a foreign id returns 200 and zero rows, never B's rows."""

    assert sweep.list_probes, "expected at least one list-filter probe"
    failures = [
        probe for probe in sweep.list_probes if probe.status != 200 or probe.returned_rows != 0
    ]
    assert failures == [], f"list filters that leaked rows: {failures}"


@pytest.mark.gate
def test_no_5xx_in_sweep(sweep: SweepResult) -> None:
    """No probe in the whole sweep produced a server error."""

    server_errors = [probe for probe in sweep.probes if probe.status >= 500] + [
        probe for probe in sweep.list_probes if probe.status >= 500
    ]
    assert server_errors == [], f"5xx responses: {server_errors}"


def test_404_shape_matches_unknown_id(sweep: SweepResult) -> None:
    """A foreign id's 404 body is byte-identical to an unknown id's, but for instance."""

    assert sweep.shape_foreign_body is not None
    assert sweep.shape_random_body is not None
    assert sweep.shape_random_status == 404
    assert sweep.shape_random_content_type.startswith("application/problem+json")
    assert sweep.shape_random_problem_valid
    foreign = dict(sweep.shape_foreign_body)
    random_body = dict(sweep.shape_random_body)
    foreign.pop("instance", None)
    random_body.pop("instance", None)
    assert foreign == random_body


def test_report_written() -> None:
    """report.md exists and ends with a zero-failure summary line."""

    assert _REPORT_PATH.exists()
    lines = [line for line in _REPORT_PATH.read_text().splitlines() if line.strip()]
    assert lines, "report.md is empty"
    summary = lines[-1]
    assert summary.startswith("probes="), summary
    assert summary.endswith("failures=0"), summary
