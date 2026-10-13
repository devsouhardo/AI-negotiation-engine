"""AI activity and audit API (#272): runs, blocked filter, audit history, tool matrix."""

import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

import httpx
from app.db.tenant import with_tenant
from app.models.agent import AgentAction, AgentRun
from app.models.audit import AuditLog
from app.models.document import Document
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.tools.permissions import JOB_TOOLS, TOOL_MATRIX
from sqlalchemy.ext.asyncio import AsyncSession

_PROMPT_TEXT = "PROMPT TEXT THAT MUST NEVER LEAVE THE DATABASE"


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid.uuid4().hex[:10]
    tenant = Tenant.new(name=f"Activity {label} {suffix}", auth_org_id=f"activity-{label}-{suffix}")
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


def _run(tenant_id: uuid.UUID, *, kind: str, status: str, error: str | None = None) -> AgentRun:
    return AgentRun(
        tenant_id=tenant_id,
        kind=kind,
        model="model-under-test",
        prompt_name=kind,
        prompt_version="v1",
        input_tokens=100,
        output_tokens=50,
        cost_usd=Decimal("0.012345"),
        status=status,
        error=error,
        subject_type="document",
        subject_id=uuid.uuid4(),
        duration_ms=420,
        request_id=f"request-{uuid.uuid4()}",
    )


async def _seed_runs(db: AsyncSession, tenant: Tenant) -> tuple[AgentRun, AgentRun]:
    async with with_tenant(db, tenant.id):
        ok = _run(tenant.id, kind="extract_quote", status="ok")
        blocked = _run(
            tenant.id, kind="draft_ask", status="blocked", error="firewall: claim_without_evidence"
        )
        db.add_all([ok, blocked])
        await db.flush()
        db.add_all(
            [
                AgentAction(
                    tenant_id=tenant.id,
                    run_id=ok.id,
                    tool="pdf_parse",
                    input={"document_id": str(uuid.uuid4()), "text": _PROMPT_TEXT},
                    output={"pages": 2, "excerpt": _PROMPT_TEXT},
                    allowed=True,
                ),
                AgentAction(
                    tenant_id=tenant.id,
                    run_id=ok.id,
                    tool="create_po",
                    input={"prompt": _PROMPT_TEXT},
                    output={"error": "tool_not_permitted"},
                    allowed=False,
                    reason="tool_not_permitted",
                ),
            ]
        )
        await db.flush()
    return ok, blocked


def _headers(
    tenant: Tenant,
    auth_headers: Callable[..., dict[str, str]],
    role: Literal["admin", "buyer"] = "buyer",
) -> dict[str, str]:
    return auth_headers(tenant.id, role, user_id=f"activity-{role}", org_id=tenant.auth_org_id)


async def test_runs_list_with_actions_and_costs(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "runs")
    ok, blocked = await _seed_runs(db, tenant)

    response = await client.get("/activity/runs", headers=_headers(tenant, auth_headers))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 2
    assert [row["id"] for row in body["items"]] == [str(blocked.id), str(ok.id)]  # newest first
    first_ok = body["items"][1]
    assert first_ok["cost_usd"] == "0.012345"
    assert first_ok["input_tokens"] == 100
    assert first_ok["output_tokens"] == 50
    assert first_ok["duration_ms"] == 420
    # The model call first (no start recorded, so the run's own time), then each tool in order.
    assert [(s["kind"], s["name"], s["allowed"], s["reason"]) for s in first_ok["steps"]] == [
        ("model", "extract_quote", True, None),
        ("tool", "pdf_parse", True, None),
        ("tool", "create_po", False, "tool_not_permitted"),
    ]

    detail = await client.get(f"/activity/runs/{ok.id}", headers=_headers(tenant, auth_headers))
    assert detail.status_code == 200
    assert detail.json()["id"] == str(ok.id)
    assert len(detail.json()["steps"]) == 3

    by_kind = await client.get(
        "/activity/runs", params={"kind": "draft_ask"}, headers=_headers(tenant, auth_headers)
    )
    assert [row["kind"] for row in by_kind.json()["items"]] == ["draft_ask"]

    # The kind filter is a prefix match, so a partially typed kind still narrows.
    by_prefix = await client.get(
        "/activity/runs", params={"kind": "dra"}, headers=_headers(tenant, auth_headers)
    )
    assert [row["kind"] for row in by_prefix.json()["items"]] == ["draft_ask"]
    # LIKE wildcards in the filter are literal.
    by_wildcard = await client.get(
        "/activity/runs", params={"kind": "%"}, headers=_headers(tenant, auth_headers)
    )
    assert by_wildcard.json()["items"] == []


async def test_blocked_runs_filter(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "blocked")
    _ok, blocked = await _seed_runs(db, tenant)

    response = await client.get(
        "/activity/runs", params={"status": "blocked"}, headers=_headers(tenant, auth_headers)
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [row["id"] for row in items] == [str(blocked.id)]
    assert items[0]["status"] == "blocked"
    assert items[0]["reason"] == "firewall: claim_without_evidence"


async def test_audit_entity_history_ordered(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "audit")
    entity_id = uuid.uuid4()
    async with with_tenant(db, tenant.id):
        for index, action in enumerate(("policy.create", "policy.update", "policy.update")):
            db.add(
                AuditLog.new(
                    tenant.id,
                    actor_type="user",
                    action=action,
                    entity_type="negotiation_policy",
                    entity_id=entity_id,
                    before={"max_concession_pct": index},
                    after={"max_concession_pct": index + 1},
                    created_at=datetime(2026, 9, 1 + index, tzinfo=UTC),
                )
            )
        db.add(
            AuditLog.new(
                tenant.id,
                actor_type="user",
                action="policy.update",
                entity_type="negotiation_policy",
                entity_id=uuid.uuid4(),
                created_at=datetime(2026, 8, 1, tzinfo=UTC),
            )
        )
        await db.flush()

    response = await client.get(
        "/activity/audit",
        params={"entity_type": "negotiation_policy", "entity_id": str(entity_id)},
        headers=_headers(tenant, auth_headers, "admin"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 3
    assert [row["action"] for row in body["items"]] == [
        "policy.update",
        "policy.update",
        "policy.create",
    ]
    assert body["items"][0]["before"] == {"max_concession_pct": 2}
    assert body["items"][0]["after"] == {"max_concession_pct": 3}
    assert body["items"][-1]["created_at"].startswith("2026-09-01")

    windowed = await client.get(
        "/activity/audit",
        params={"action": "policy.update", "from": "2026-09-02T12:00:00Z"},
        headers=_headers(tenant, auth_headers, "admin"),
    )
    assert windowed.json()["total"] == 1


async def test_audit_rows_name_and_link_their_entity(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """The entity column reads a name and links its screen, not a bare id (#621)."""
    tenant = await _tenant(db, "audit-names")
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id, name="Apex Packaging Co", normalized_name="apex"
        )
        db.add(supplier)
        await db.flush()
        db.add(
            AuditLog.new(
                tenant.id,
                actor_type="user",
                action="supplier.update",
                entity_type="supplier",
                entity_id=supplier.id,
            )
        )
        await db.flush()

    response = await client.get(
        "/activity/audit",
        params={"entity_type": "supplier"},
        headers=_headers(tenant, auth_headers, "admin"),
    )

    assert response.status_code == 200, response.text
    row = response.json()["items"][0]
    assert row["entity_name"] == "Apex Packaging Co"


async def test_runs_name_their_subject_and_count_by_status(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """A run names its subject and how it arrived; the status tabs get counts (#794)."""

    tenant = await _tenant(db, "subject")
    async with with_tenant(db, tenant.id):
        document = Document.new(
            tenant_id=tenant.id,
            storage_key="activity/invoice.pdf",
            filename="invoice_apex.pdf",
            mime="application/pdf",
            sha256=uuid.uuid4().hex,
            source="email",
            kind="invoice",
            status="quarantined",
            meta={},
        )
        db.add(document)
        await db.flush()
        held = _run(
            tenant.id, kind="classify_document", status="blocked", error="sender unverified"
        )
        held.subject_id = document.id
        db.add(held)
        await db.flush()
    await _seed_runs(db, tenant)
    headers = _headers(tenant, auth_headers)

    body = (await client.get("/activity/runs", headers=headers)).json()
    named = next(row for row in body["items"] if row["kind"] == "classify_document")
    assert named["subject_name"] == "invoice_apex.pdf"
    assert named["subject_source"] == "email"
    # A subject with no row behind it stays unnamed rather than guessed.
    unnamed = next(row for row in body["items"] if row["kind"] == "extract_quote")
    assert (unnamed["subject_name"], unnamed["subject_source"]) == (None, None)
    assert body["counts"] == {"all": 3, "ok": 1, "blocked": 2, "error": 0}

    # Counts follow the job filter but not the status filter, so every status tab keeps its number.
    filtered = await client.get(
        "/activity/runs",
        params={"kind": "classify_document", "status": "ok"},
        headers=headers,
    )
    assert filtered.json()["total"] == 0
    assert filtered.json()["counts"] == {"all": 1, "ok": 0, "blocked": 1, "error": 0}


async def test_counts_cover_every_run_and_audit_row(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "counts")
    await _seed_runs(db, tenant)
    async with with_tenant(db, tenant.id):
        db.add(
            AuditLog.new(
                tenant.id,
                actor_type="system",
                action="document.status",
                entity_type="document",
                entity_id=uuid.uuid4(),
            )
        )
        await db.flush()

    response = await client.get("/activity/counts", headers=_headers(tenant, auth_headers))
    assert response.status_code == 200, response.text
    assert response.json() == {"runs": 2, "audit": 1}


async def test_audit_rows_name_their_actor(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """The Who column reads a person's name; APRON's own rows carry none (#794)."""

    tenant = await _tenant(db, "actor")
    suffix = uuid.uuid4().hex[:10]
    person = AppUser(
        auth_user_id=f"activity-actor-{suffix}",
        email=f"lena+{suffix}@example.test",
        name="Lena Fischer",
    )
    db.add(person)
    await db.flush()
    await db.commit()
    async with with_tenant(db, tenant.id):
        for index, (actor_type, actor_id) in enumerate((("user", person.id), ("system", None))):
            db.add(
                AuditLog.new(
                    tenant.id,
                    actor_type=actor_type,
                    actor_id=actor_id,
                    action="policy.update",
                    entity_type="negotiation_policy",
                    entity_id=uuid.uuid4(),
                    created_at=datetime(2026, 9, 2 - index, tzinfo=UTC),
                )
            )
        await db.flush()

    body = (await client.get("/activity/audit", headers=_headers(tenant, auth_headers))).json()
    assert [row["actor_name"] for row in body["items"]] == ["Lena Fischer", None]


async def test_tools_matrix_matches_code(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "tools")
    response = await client.get("/activity/tools", headers=_headers(tenant, auth_headers))
    assert response.status_code == 200, response.text
    assert response.json() == [
        {"tool": name, "agent_may_call": rule.agent_may_call, "requires": rule.requires}
        for name, rule in TOOL_MATRIX.items()
    ]
    assert {"create_po", "change_policy", "modify_contract"} <= set(TOOL_MATRIX)
    assert all(not TOOL_MATRIX[name].agent_may_call for name in ("create_po", "change_policy"))


def test_matrix_covers_every_tool_name_in_the_test_suite() -> None:
    """Every ``tool="..."`` an agent_action fixture uses is a row of the matrix."""

    names: set[str] = set()
    for path in Path(__file__).parents[1].rglob("*.py"):
        names.update(re.findall(r'\btool="([a-z_]+)"', path.read_text()))
    assert names, "no tool names found under tests/"
    assert names <= set(TOOL_MATRIX), names - set(TOOL_MATRIX)


async def test_no_prompt_text_in_payloads(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "secret")
    ok, _blocked = await _seed_runs(db, tenant)
    async with with_tenant(db, tenant.id):
        # A document status audit snapshots the row, parsed text included.
        db.add(
            AuditLog.new(
                tenant.id,
                actor_type="system",
                action="document.status",
                entity_type="document",
                entity_id=uuid.uuid4(),
                after={"status": "quarantined", "meta": {"text": _PROMPT_TEXT}},
            )
        )
        await db.flush()
    headers = _headers(tenant, auth_headers)
    for path in ("/activity/runs", f"/activity/runs/{ok.id}", "/activity/audit"):
        response = await client.get(path, headers=headers)
        assert response.status_code == 200
        assert _PROMPT_TEXT not in response.text, path
        assert "prompt" not in response.text.lower().replace("prompt_", ""), path
    audit = (await client.get("/activity/audit", headers=headers)).json()
    assert audit["items"][0]["after"] == {"status": "quarantined"}


async def test_cross_tenant_404(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    owner = await _tenant(db, "owner")
    other = await _tenant(db, "other")
    ok, _blocked = await _seed_runs(db, owner)
    run_id = ok.id
    headers = _headers(other, auth_headers)  # built before the 404 expires the instances

    response = await client.get(f"/activity/runs/{run_id}", headers=headers)
    assert response.status_code == 404
    listed = await client.get("/activity/runs", headers=headers)
    assert listed.json()["total"] == 0


async def test_run_steps_carry_start_duration_tokens_and_cost(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """Each step has its start and duration; the model step has the tokens and cost (#796)."""

    tenant = await _tenant(db, "steps")
    start = datetime(2026, 10, 12, 10, 12, 2, tzinfo=UTC)
    async with with_tenant(db, tenant.id):
        held = _run(
            tenant.id,
            kind="classify_document",
            status="blocked",
            error="sender unverified: header From apex-pack-billing.example",
        )
        held.block_code = "sender_unverified"
        held.started_at = start + timedelta(milliseconds=200)
        held.duration_ms = 1400
        db.add(held)
        await db.flush()
        db.add(
            AgentAction(
                tenant_id=tenant.id,
                run_id=held.id,
                tool="eml_unwrap",
                input={},
                allowed=True,
                created_at=start,
                duration_ms=200,
            )
        )
        await db.flush()

    body = (
        await client.get(f"/activity/runs/{held.id}", headers=_headers(tenant, auth_headers))
    ).json()

    assert body["block_code"] == "sender_unverified"
    assert body["reason"].startswith("sender unverified")
    assert body["steps"] == [
        {
            "kind": "tool",
            "name": "eml_unwrap",
            "started_at": "2026-10-12T10:12:02Z",
            "duration_ms": 200,
            "allowed": True,
            "reason": None,
            "input_tokens": None,
            "output_tokens": None,
            "cost_usd": None,
        },
        {
            "kind": "model",
            "name": "classify_document",
            "started_at": "2026-10-12T10:12:02.200000Z",
            "duration_ms": 1400,
            "allowed": True,
            "reason": None,
            "input_tokens": 100,
            "output_tokens": 50,
            "cost_usd": "0.012345",
        },
    ]
    # What the job may use comes from the registry in code, not from what it asked for.
    assert body["allowed_tools"] == list(JOB_TOOLS["classify_document"])


def test_job_tools_name_only_tools_the_ai_may_call_and_cover_every_prompt() -> None:
    prompts = Path(__file__).parents[2] / "app" / "ai" / "prompts"
    jobs = {path.name.split(".")[0] for path in prompts.glob("*.v*.md")}
    assert jobs <= set(JOB_TOOLS), jobs - set(JOB_TOOLS)
    for job, tools in JOB_TOOLS.items():
        for tool in tools:
            rule = TOOL_MATRIX[tool]
            # A job lists what it may use on its own: never a human-only or approval-gated action.
            assert rule.agent_may_call, (job, tool)
            assert not rule.requires.startswith("control plane only"), (job, tool)


async def test_audit_finds_a_record_by_its_name(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """Find a record by what a person calls it: a supplier, an item, or a pair naming it (#796)."""

    tenant = await _tenant(db, "audit-search")
    suffix = uuid.uuid4().hex[:10]
    owner = AppUser(auth_user_id=f"activity-search-{suffix}", email=f"o+{suffix}@example.test")
    db.add(owner)
    await db.flush()
    await db.commit()
    async with with_tenant(db, tenant.id):
        apex = Supplier.new(tenant_id=tenant.id, name="Apex Packaging Co", normalized_name="apex")
        bluepeak = Supplier.new(tenant_id=tenant.id, name="Bluepeak", normalized_name="bluepeak")
        film = CanonicalItem.new(tenant_id=tenant.id, name="Stretch film 50% off", base_unit="roll")
        db.add_all([apex, bluepeak, film])
        await db.flush()
        deal = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=bluepeak.id,
            canonical_item_id=film.id,
            owner_user_id=owner.id,
            currency="USD",
        )
        db.add(deal)
        await db.flush()
        for entity_type, entity_id in (
            ("supplier", apex.id),
            ("supplier", bluepeak.id),
            ("canonical_item", film.id),
            ("negotiation", deal.id),
        ):
            db.add(
                AuditLog.new(
                    tenant.id,
                    actor_type="system",
                    action=f"{entity_type}.update",
                    entity_type=entity_type,
                    entity_id=entity_id,
                )
            )
        await db.flush()
    headers = _headers(tenant, auth_headers)

    async def found(name: str) -> list[str]:
        response = await client.get(
            "/activity/audit", params={"entity_name": name}, headers=headers
        )
        assert response.status_code == 200, response.text
        return sorted(row["entity_name"] for row in response.json()["items"])

    assert await found("apex") == ["Apex Packaging Co"]
    # A pair is found by either of its names.
    assert await found("BLUEPEAK") == ["Bluepeak", "Bluepeak, Stretch film 50% off"]
    assert await found("film") == ["Bluepeak, Stretch film 50% off", "Stretch film 50% off"]
    # LIKE wildcards are literal.
    assert await found("50%") == ["Bluepeak, Stretch film 50% off", "Stretch film 50% off"]
    assert await found("_") == []


async def test_out_of_range_query_values_are_422_not_500(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """Contract fuzz findings: offset past bigint, year 1 at +00:01, and NUL text all 500ed."""

    tenant = await _tenant(db, "range")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    year_one_east = "0001-01-01T00%3A00%3A00%2B00%3A01"
    shared = ["offset=9223372036854775808", f"from={year_one_east}", f"to={year_one_east}"]
    cases = [
        *(f"/activity/runs?{query}" for query in shared),
        *(
            f"/activity/audit?{query}"
            for query in [*shared, "entity_type=%00", "action=%00", "entity_name=%00"]
        ),
    ]
    for url in cases:
        response = await client.get(url, headers=headers)
        assert response.status_code == 422, (url, response.text)
        assert response.headers["content-type"].startswith("application/problem+json")


COVERS = [
    "GET /activity/audit",
    "GET /activity/counts",
    "GET /activity/runs",
    "GET /activity/runs/{run_id}",
    "GET /activity/tools",
]
