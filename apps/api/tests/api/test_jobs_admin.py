"""Job observability API tests: list/inspect/retry, redaction, metrics, cleanup."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import app.jobs.cleanup as cleanup_job
import httpx
import pytest
from app.config import Settings
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.job import Job
from app.models.tenant import Tenant
from app.models.worker_heartbeat import WorkerHeartbeat
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Jobs {label} {suffix}",
        auth_org_id=f"jobs-{label}-{suffix}",
        slug=f"jobs-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


def _job(  # noqa: PLR0913 -- test fixture builder, one keyword per job field under test
    tenant: Tenant | None,
    *,
    name: str = "test.job",
    status: str = "queued",
    attempts: int = 0,
    payload: dict[str, object] | None = None,
    run_at: datetime | None = None,
) -> Job:
    job = Job.new(
        name=name,
        payload=payload if payload is not None else {},
        idempotency_key=f"test:{name}:{uuid4()}",
        tenant_id=None if tenant is None else tenant.id,
        run_at=run_at,
    )
    job.status = status
    job.attempts = attempts
    return job


async def test_buyer_403(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "buyer")
    job = _job(tenant, status="dead")
    db.add(job)
    await db.flush()
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    list_response = await client.get("/jobs", headers=headers)
    retry_response = await client.post(f"/jobs/{job.id}/retry", headers=headers)

    assert list_response.status_code == 403
    assert retry_response.status_code == 403


async def test_list_filters_by_status_and_name(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "filters")
    dead_alpha = _job(tenant, name="alpha", status="dead")
    queued_alpha = _job(tenant, name="alpha", status="queued")
    dead_beta = _job(tenant, name="beta", status="dead")
    db.add_all([dead_alpha, queued_alpha, dead_beta])
    await db.flush()
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await client.get(
        "/jobs", headers=headers, params={"status": "dead", "name": "alpha"}
    )

    assert response.status_code == 200
    ids = {row["id"] for row in response.json()}
    assert ids == {str(dead_alpha.id)}


async def test_list_scoped_to_caller_tenant_unless_operator(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant_a = await _tenant(db, "scope-a")
    tenant_b = await _tenant(db, "scope-b")
    job_a = _job(tenant_a, name="scoped")
    job_b = _job(tenant_b, name="scoped")
    db.add_all([job_a, job_b])
    await db.flush()
    admin_headers = auth_headers(tenant_a.id, "admin", org_id=tenant_a.auth_org_id)
    operator_headers = auth_headers(
        tenant_a.id,
        "admin",
        user_id="user_operator",
        org_id=tenant_a.auth_org_id,
        is_operator=True,
    )

    own_tenant = await client.get("/jobs", headers=admin_headers)
    cross_tenant_denied = await client.get(
        "/jobs", headers=admin_headers, params={"tenant_id": str(tenant_b.id)}
    )
    cross_tenant_as_operator = await client.get(
        "/jobs", headers=operator_headers, params={"tenant_id": str(tenant_b.id)}
    )

    assert own_tenant.status_code == 200
    assert {row["id"] for row in own_tenant.json()} == {str(job_a.id)}
    assert cross_tenant_denied.status_code == 403
    assert cross_tenant_as_operator.status_code == 200
    assert {row["id"] for row in cross_tenant_as_operator.json()} == {str(job_b.id)}


async def test_retry_dead_job_requeues_and_audits(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "retry")
    job = _job(tenant, status="dead", attempts=5)
    db.add(job)
    await db.flush()
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await client.post(f"/jobs/{job.id}/retry", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body == {"id": str(job.id), "status": "queued", "attempts": 0}
    await db.refresh(job)
    assert job.status == "queued"
    assert job.attempts == 0
    await db.commit()
    async with with_tenant(db, tenant.id):
        audit_row = await db.scalar(
            select(AuditLog).where(
                AuditLog.action == "job.retried",
                AuditLog.entity_id == job.id,
            )
        )
    assert audit_row is not None
    assert audit_row.actor_type == "user"
    assert audit_row.before == {"status": "dead", "attempts": 5}
    assert audit_row.after == {"status": "queued", "attempts": 0}


async def test_retry_running_job_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "running")
    job = _job(tenant, status="running", attempts=1)
    job.locked_at = datetime.now(UTC)
    job.locked_by = "worker-x"
    db.add(job)
    await db.flush()
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await client.post(f"/jobs/{job.id}/retry", headers=headers)

    assert response.status_code == 409
    assert response.json()["type"] == "job_not_retryable"


async def test_payload_redaction(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "redact")
    job = _job(
        tenant,
        payload={
            "document_id": "keep-me",
            "auth_token": "super-secret-value",
            "api_secret": "another-secret",
            "callback_url": "https://example.test/callback?sig=abc",
        },
    )
    db.add(job)
    await db.flush()
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await client.get(f"/jobs/{job.id}", headers=headers)

    assert response.status_code == 200
    payload = response.json()["payload"]
    assert payload["document_id"] == "keep-me"
    for key in ("auth_token", "api_secret", "callback_url"):
        assert payload[key].startswith("sha256:")
        assert "secret" not in payload[key]


async def test_metrics_lite_counts_and_token_required(
    app: FastAPI,
    db: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_TOKEN", SecretStr("test-metrics-token"))
    now = datetime.now(UTC)
    dead = _job(None, name="metrics.dead", status="dead")
    queued = _job(None, name="metrics.queued", run_at=now - timedelta(seconds=120))
    db.add_all([dead, queued])
    heartbeat = WorkerHeartbeat(
        worker_id=f"w-{uuid4().hex[:8]}", last_seen_at=now - timedelta(seconds=30)
    )
    db.add(heartbeat)
    await db.flush()

    external_transport = httpx.ASGITransport(app=app, client=("8.8.8.8", 4000))
    async with httpx.AsyncClient(transport=external_transport, base_url="http://test") as external:
        no_token = await external.get("/metrics-lite")
        wrong_token = await external.get("/metrics-lite", headers={"X-Metrics-Token": "wrong"})
        authorized = await external.get(
            "/metrics-lite", headers={"X-Metrics-Token": "test-metrics-token"}
        )

    assert no_token.status_code == 403
    assert wrong_token.status_code == 403
    assert authorized.status_code == 200
    body = authorized.json()
    # Other tests in the same run commit real job/heartbeat rows outside this
    # test's rolled-back transaction, so assert this test's contribution
    # rather than an exact table-wide count.
    assert body["dead_jobs"] >= 1
    assert body["queued_jobs"] >= 1
    assert body["oldest_queued_seconds"] >= 120
    assert 0 <= body["worker_last_seen_seconds"] < 999_999

    internal_transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=internal_transport, base_url="http://test") as internal:
        internal_response = await internal.get("/metrics-lite")
    assert internal_response.status_code == 200


async def test_metrics_lite_counts_recent_responses_and_server_errors(app: FastAPI) -> None:
    """The 5xx-rate alert reads these: five minutes of this process's responses (#658)."""

    async def crash() -> None:
        raise RuntimeError("boom")

    app.add_api_route("/test/crash", crash)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        before = (await client.get("/metrics-lite")).json()
        assert (await client.get("/test/crash")).status_code == 500
        await client.get("/healthz")
        app.state.metrics_cache = None
        after = (await client.get("/metrics-lite")).json()

    assert after["server_errors_5m"] - before["server_errors_5m"] == 1
    assert after["requests_5m"] - before["requests_5m"] >= 3


def test_recent_responses_forget_after_five_minutes() -> None:
    from app.middleware.responses import RecentResponses  # noqa: PLC0415

    recent = RecentResponses()
    recent.record(500, now=0)
    recent.record(200, now=60)

    assert recent.totals(now=120) == (2, 1)
    assert recent.totals(now=330) == (1, 0)


async def test_cleanup_deletes_only_old_done_jobs(db: AsyncSession) -> None:
    now = datetime.now(UTC)
    old_done = _job(None, name="cleanup.old-done", status="done")
    recent_done = _job(None, name="cleanup.recent-done", status="done")
    old_dead = _job(None, name="cleanup.old-dead", status="dead")
    db.add_all([old_done, recent_done, old_dead])
    await db.flush()
    old_done.updated_at = now - timedelta(days=31)
    recent_done.updated_at = now - timedelta(days=1)
    old_dead.updated_at = now - timedelta(days=31)
    await db.flush()

    await cleanup_job.job_cleanup(db, {})

    remaining_ids = set((await db.scalars(select(Job.id))).all())
    assert old_done.id not in remaining_ids
    assert recent_done.id in remaining_ids
    assert old_dead.id in remaining_ids


COVERS = [
    "GET /jobs",
    "GET /jobs/{job_id}",
    "POST /jobs/{job_id}/retry",
]
