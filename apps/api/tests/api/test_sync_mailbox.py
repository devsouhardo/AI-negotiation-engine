"""Mailbox sync job tests against a recorded Nylas."""

import base64
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import app.jobs.handlers  # noqa: F401 -- registers the mailbox job handlers
import httpx
import pytest
from app.config import Settings
from app.db.tenant import with_tenant
from app.integrations.nylas import NylasClient
from app.jobs.cron import CRON_SCHEDULES
from app.jobs.registry import handlers
from app.jobs.sync_mailbox import INGEST_JOB, SYNC_ALL_JOB, SYNC_JOB, sync_mailbox
from app.models.document import Document, DocumentSource
from app.models.job import Job
from app.models.mailbox import MailboxConnection, MailboxStatus
from app.models.tenant import Tenant
from freezegun import freeze_time
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories import TenantIds

GRANT = "grant-sync-1"


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> NylasClient:
    return NylasClient(
        api_uri="https://api.us.nylas.com",
        client_id="client-test",
        api_key="nyk_test",
        transport=httpx.MockTransport(handler),
    )


def _pages(*pages: tuple[list[str], str | None]) -> Callable[[httpx.Request], httpx.Response]:
    """Serve message pages in order, recording the query each one was asked with."""

    calls: list[dict[str, str]] = []
    remaining = list(pages)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(dict(request.url.params))
        ids, next_cursor = remaining.pop(0) if remaining else ([], None)
        return httpx.Response(
            200,
            json={
                "data": [{"id": identifier, "date": 1_760_000_000} for identifier in ids],
                "next_cursor": next_cursor or "",
            },
        )

    handler.calls = calls  # type: ignore[attr-defined]
    return handler


async def _mailbox(
    db: AsyncSession,
    label: str,
    *,
    folder_id: str | None = "Label_9",
    status: MailboxStatus = MailboxStatus.CONNECTED,
    last_synced_at: datetime | None = None,
) -> MailboxConnection:
    tenant = Tenant(
        id=TenantIds.first,
        name=f"Sync {label}",
        slug=f"sync-{label}",
        auth_org_id=f"org-sync-{label}",
        ingest_key=f"sync-key-{label}",
    )
    mailbox = MailboxConnection.new(
        tenant_id=tenant.id,
        provider="google",
        grant_id=GRANT,
        email_address="buyer@harborfresh.test",
        folder_id=folder_id,
        folder_name="Supplier quotes",
    )
    mailbox.status = status.value
    mailbox.last_synced_at = last_synced_at
    async with with_tenant(db, tenant.id) as scoped:
        scoped.add(tenant)
        await scoped.flush()
        scoped.add(mailbox)
        await scoped.flush()
    return mailbox


async def _jobs(db: AsyncSession) -> list[Job]:
    return list((await db.scalars(select(Job).where(Job.name == INGEST_JOB))).all())


@pytest.mark.asyncio
async def test_enqueues_one_ingest_job_per_message(db: AsyncSession) -> None:
    mailbox = await _mailbox(db, "enqueue")
    client = _client(_pages((["m1", "m2"], None)))

    async with with_tenant(db, mailbox.tenant_id) as scoped:
        result = await sync_mailbox(scoped, client, mailbox)

    assert result.queued == 2
    assert result.error is None
    jobs = await _jobs(db)
    assert {job.payload["message_id"] for job in jobs} == {"m1", "m2"}
    assert all(job.tenant_id == mailbox.tenant_id for job in jobs)
    # The jobs API returns payloads, and grant_id is never returned by the API.
    assert all("grant_id" not in job.payload for job in jobs)


@pytest.mark.asyncio
async def test_a_message_already_queued_is_a_noop(db: AsyncSession) -> None:
    mailbox = await _mailbox(db, "duplicate")

    async with with_tenant(db, mailbox.tenant_id) as scoped:
        first = await sync_mailbox(scoped, _client(_pages((["m1"], None))), mailbox)
    # The same message coming back on a later run, which is what any overlap
    # between received_after and the folder's contents produces.
    async with with_tenant(db, mailbox.tenant_id) as scoped:
        second = await sync_mailbox(scoped, _client(_pages((["m1"], None))), mailbox)

    assert first.queued == 1
    assert second.queued == 0
    assert len(await _jobs(db)) == 1


@pytest.mark.asyncio
async def test_a_mailbox_without_a_folder_is_a_noop(db: AsyncSession) -> None:
    mailbox = await _mailbox(db, "nofolder", folder_id=None)
    handler = _pages((["m1"], None))

    async with with_tenant(db, mailbox.tenant_id) as scoped:
        result = await sync_mailbox(scoped, _client(handler), mailbox)

    assert result.queued == 0
    assert handler.calls == []  # type: ignore[attr-defined]
    assert await _jobs(db) == []


@pytest.mark.asyncio
async def test_a_revoked_mailbox_is_never_read(db: AsyncSession) -> None:
    mailbox = await _mailbox(db, "revoked", status=MailboxStatus.REVOKED)
    handler = _pages((["m1"], None))

    async with with_tenant(db, mailbox.tenant_id) as scoped:
        result = await sync_mailbox(scoped, _client(handler), mailbox)

    assert result.queued == 0
    assert handler.calls == []  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_pages_until_the_cursor_runs_out_then_stamps_last_synced_at(
    db: AsyncSession,
) -> None:
    mailbox = await _mailbox(db, "paging")
    handler = _pages((["m1"], "page-2"), (["m2"], None))

    async with with_tenant(db, mailbox.tenant_id) as scoped:
        result = await sync_mailbox(scoped, _client(handler), mailbox)

    assert result.queued == 2
    calls = handler.calls  # type: ignore[attr-defined]
    assert calls[0]["in"] == "Label_9"
    assert calls[1] == {**calls[0], "page_token": "page-2"}
    assert mailbox.cursor is None
    assert mailbox.last_synced_at is not None


@pytest.mark.asyncio
async def test_the_next_run_only_asks_for_mail_after_the_last_sync(db: AsyncSession) -> None:
    synced_at = datetime(2026, 9, 1, 12, 0, tzinfo=UTC)
    mailbox = await _mailbox(db, "incremental", last_synced_at=synced_at)
    tenant_id = mailbox.tenant_id
    handler = _pages(([], None))

    async with with_tenant(db, tenant_id) as scoped:
        await sync_mailbox(scoped, _client(handler), mailbox)

    assert handler.calls[0]["received_after"] == str(  # type: ignore[attr-defined]
        int(synced_at.timestamp())
    )


@pytest.mark.asyncio
async def test_a_revoked_grant_stops_the_connection_and_keeps_the_cursor(
    db: AsyncSession,
) -> None:
    mailbox = await _mailbox(db, "grantgone")
    tenant_id, mailbox_id = mailbox.tenant_id, mailbox.id
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if len(calls) == 1:
            return httpx.Response(
                200,
                json={"data": [{"id": "m1"}], "next_cursor": "page-2"},
            )
        return httpx.Response(401, text="grant revoked")

    async with with_tenant(db, tenant_id) as scoped:
        result = await sync_mailbox(scoped, _client(handler), mailbox)

    assert result.failed
    async with with_tenant(db, tenant_id) as scoped:
        stored = await scoped.get(MailboxConnection, mailbox_id)
    assert stored is not None
    assert stored.status == MailboxStatus.ERROR.value
    # The retry resumes on the page that failed rather than rescanning.
    assert stored.cursor == "page-2"
    assert stored.last_error is not None


@pytest.mark.asyncio
async def test_a_temporary_failure_leaves_the_connection_connected(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    mailbox = await _mailbox(db, "transient")
    tenant_id, mailbox_id = mailbox.tenant_id, mailbox.id

    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, text="service unavailable")

    async def fake_sleep(delay: float) -> None:
        del delay

    monkeypatch.setattr("app.integrations.retry.asyncio.sleep", fake_sleep)

    async with with_tenant(db, tenant_id) as scoped:
        result = await sync_mailbox(scoped, _client(handler), mailbox)

    assert result.error is not None
    assert result.error.retryable
    # The client's own retry_async loop exhausts its attempts before
    # sync_mailbox ever sees the failure, so this is every retry, not one call.
    assert calls > 1
    async with with_tenant(db, tenant_id) as scoped:
        stored = await scoped.get(MailboxConnection, mailbox_id)
    assert stored is not None
    assert stored.status == MailboxStatus.CONNECTED.value


@freeze_time("2026-10-04 10:07:30+00:00")
@pytest.mark.asyncio
async def test_cron_enqueues_sync_per_connected_mailbox(
    db: AsyncSession, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready = await _mailbox(db, "cron")
    tenant_id = ready.tenant_id
    no_folder = MailboxConnection.new(
        tenant_id=tenant_id,
        provider="google",
        grant_id="grant-no-folder",
        email_address="nofolder@harborfresh.test",
    )
    revoked = MailboxConnection.new(
        tenant_id=tenant_id,
        provider="google",
        grant_id="grant-revoked",
        email_address="revoked@harborfresh.test",
        folder_id="Label_9",
    )
    revoked.status = MailboxStatus.REVOKED.value
    async with with_tenant(db, tenant_id) as scoped:
        scoped.add_all([no_folder, revoked])
    ours = {str(ready.id), str(no_folder.id), str(revoked.id)}

    async def sync_jobs() -> list[Job]:
        rows = (await db.scalars(select(Job).where(Job.name == SYNC_JOB))).all()
        return [row for row in rows if row.payload["mailbox_connection_id"] in ours]

    assert SYNC_ALL_JOB in {spec["name"] for spec in CRON_SCHEDULES}
    fan_out = handlers()[SYNC_ALL_JOB]

    disabled = settings.model_copy(update={"NYLAS_ENABLED": False})
    monkeypatch.setattr("app.jobs.handlers.get_settings", lambda: disabled)
    await fan_out(db, {})
    assert await sync_jobs() == []

    enabled = settings.model_copy(update={"NYLAS_ENABLED": True})
    monkeypatch.setattr("app.jobs.handlers.get_settings", lambda: enabled)
    await fan_out(db, {})
    # A retried fan-out in the same slot collapses onto the same keys.
    await fan_out(db, {})

    jobs = await sync_jobs()
    assert [(job.payload, job.tenant_id) for job in jobs] == [
        ({"mailbox_connection_id": str(ready.id)}, tenant_id)
    ]
    assert jobs[0].idempotency_key == f"{SYNC_JOB}:{ready.id}:2026-10-04T10:05:00+00:00"


@pytest.mark.asyncio
async def test_email_ingest_job_fetches_raw_mime_and_creates_document(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    mailbox = await _mailbox(db, "ingest")
    tenant_id = mailbox.tenant_id
    raw = (Path(__file__).parents[1] / "fixtures" / "eml" / "direct.eml").read_bytes()
    raw_mime_paths: list[str] = []

    def nylas(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/messages"):
            return httpx.Response(200, json={"data": [{"id": "m1"}]})
        raw_mime_paths.append(f"{request.url.path}?{request.url.query.decode()}")
        encoded = base64.urlsafe_b64encode(raw).decode().rstrip("=")
        return httpx.Response(200, json={"data": {"raw_mime": encoded}})

    stored: dict[str, bytes] = {}

    class FakeStorage:
        def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
            del content_type
            stored[key] = data

    monkeypatch.setattr("app.integrations.email_inbound.get_storage", lambda _: FakeStorage())
    monkeypatch.setattr(
        NylasClient, "from_settings", classmethod(lambda cls, *_, **__: _client(nylas))
    )

    async with with_tenant(db, tenant_id) as scoped:
        await sync_mailbox(scoped, _client(nylas), mailbox)
        [job] = await _jobs(scoped)
    # The worker runs a tenant job inside that tenant's context.
    async with with_tenant(db, tenant_id) as scoped:
        await handlers()[INGEST_JOB](scoped, job.payload)

    assert raw_mime_paths == [f"/v3/grants/{GRANT}/messages/m1?fields=raw_mime"]
    async with with_tenant(db, tenant_id) as scoped:
        document = await scoped.scalar(
            select(Document).where(
                Document.message_id == "<quote-2026-0915-001@harborfresh.example.com>"
            )
        )
    assert document is not None
    assert document.source == DocumentSource.GMAIL.value
    assert document.meta["recipient"] == mailbox.email_address
    assert stored == {document.storage_key: raw}


COVERS: list[str] = []
