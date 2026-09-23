"""Fault-injection proofs for mailbox sync: Nylas retries are safe and idempotent."""

from uuid import uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.integrations.nylas import NylasClient
from app.jobs.sync_mailbox import INGEST_JOB, sync_mailbox
from app.models.audit import AuditLog
from app.models.job import Job
from app.models.mailbox import MailboxConnection, MailboxStatus
from app.models.tenant import Tenant
from sqlalchemy.ext.asyncio import AsyncSession
from tests.security.faults import Timeout, count, freeze_backoff, script_responses

GRANT = "grant-retry-1"


async def _mailbox(db: AsyncSession, label: str, *, cursor: str | None = None) -> MailboxConnection:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Retry Nylas {label} {suffix}",
        auth_org_id=f"retry-nylas-{label}-{suffix}",
        slug=f"retry-nylas-{label}-{suffix}",
    )
    db.add(tenant)
    # id is a Python-side default that only fires on flush: it must be
    # populated before anything below reads tenant.id. Commit closes the
    # autobegin transaction flush opened, so with_tenant's own begin() below
    # does not collide with an already-open one.
    await db.flush()
    await db.commit()
    mailbox = MailboxConnection.new(
        tenant_id=tenant.id,
        provider="google",
        grant_id=GRANT,
        email_address="buyer@harborfresh.test",
        folder_id="Label_9",
        folder_name="Supplier quotes",
    )
    mailbox.cursor = cursor
    async with with_tenant(db, tenant.id) as scoped:
        scoped.add(mailbox)
        await scoped.flush()
    return mailbox


def _client(
    handler: httpx.MockTransport | object,
    *,
    session: AsyncSession | None = None,
) -> NylasClient:
    return NylasClient(
        api_uri="https://api.us.nylas.com",
        client_id="client-retry",
        api_key="nyk_retry",
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
        session=session,
    )


@pytest.mark.gate
@pytest.mark.asyncio
async def test_timeout_then_ok_queues_each_message_once(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    backoff = freeze_backoff(monkeypatch)
    mailbox = await _mailbox(db, "timeout")
    handler = script_responses(
        [Timeout, (200, {"data": [{"id": "m1"}, {"id": "m2"}], "next_cursor": ""})]
    )

    async with with_tenant(db, mailbox.tenant_id) as scoped:
        result = await sync_mailbox(scoped, _client(handler, session=scoped), mailbox)
        assert await count(
            scoped,
            AuditLog,
            tenant_id=mailbox.tenant_id,
            action="external_call",
        ) == len(handler.calls)  # type: ignore[attr-defined]

    assert result.error is None
    assert result.queued == 2
    assert backoff.delays == [1.0]
    assert len(handler.calls) == 2  # type: ignore[attr-defined]
    async with with_tenant(db, mailbox.tenant_id) as scoped:
        assert await count(scoped, Job, name=INGEST_JOB) == 2
        # One external_call audit row per real network attempt: the scripted
        # timeout plus the successful retry, not one row per message queued.
        assert (
            await count(
                scoped,
                AuditLog,
                tenant_id=mailbox.tenant_id,
                action="external_call",
            )
            == 2
        )


@pytest.mark.gate
@pytest.mark.asyncio
async def test_second_sync_same_page_is_noop(db: AsyncSession) -> None:
    mailbox = await _mailbox(db, "duplicate")
    first_handler = script_responses([(200, {"data": [{"id": "m1"}], "next_cursor": ""})])
    second_handler = script_responses([(200, {"data": [{"id": "m1"}], "next_cursor": ""})])

    async with with_tenant(db, mailbox.tenant_id) as scoped:
        first = await sync_mailbox(scoped, _client(first_handler, session=scoped), mailbox)
    # The same page coming back on a retried or overlapping run.
    async with with_tenant(db, mailbox.tenant_id) as scoped:
        second = await sync_mailbox(scoped, _client(second_handler, session=scoped), mailbox)

    assert first.queued == 1
    assert second.queued == 0
    async with with_tenant(db, mailbox.tenant_id) as scoped:
        assert await count(scoped, Job, name=INGEST_JOB) == 1
        assert await count(
            scoped,
            AuditLog,
            tenant_id=mailbox.tenant_id,
            action="external_call",
        ) == (
            len(first_handler.calls) + len(second_handler.calls)  # type: ignore[attr-defined]
        )


@pytest.mark.gate
@pytest.mark.asyncio
async def test_503_keeps_connection_connected_and_preserves_cursor(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    freeze_backoff(monkeypatch)
    mailbox = await _mailbox(db, "fivethree", cursor="existing-cursor")
    tenant_id, mailbox_id = mailbox.tenant_id, mailbox.id
    handler = script_responses([503])  # every attempt fails; retries exhaust

    async with with_tenant(db, tenant_id) as scoped:
        result = await sync_mailbox(scoped, _client(handler, session=scoped), mailbox)
        assert await count(
            scoped,
            AuditLog,
            tenant_id=tenant_id,
            action="external_call",
        ) == len(handler.calls)  # type: ignore[attr-defined]

    assert result.failed
    assert result.error is not None
    assert result.error.retryable
    # DEFAULT_ATTEMPTS in app.integrations.retry: the client's own loop
    # exhausts every attempt before sync_mailbox ever sees the failure.
    assert len(handler.calls) == 5  # type: ignore[attr-defined]
    async with with_tenant(db, tenant_id) as scoped:
        stored = await scoped.get(MailboxConnection, mailbox_id)
    assert stored is not None
    assert stored.status == MailboxStatus.CONNECTED.value
    assert stored.last_error is not None
    assert stored.cursor == "existing-cursor"


@pytest.mark.gate
@pytest.mark.asyncio
async def test_401_marks_connection_error(db: AsyncSession) -> None:
    mailbox = await _mailbox(db, "unauthorized")
    tenant_id, mailbox_id = mailbox.tenant_id, mailbox.id
    handler = script_responses([401])

    async with with_tenant(db, tenant_id) as scoped:
        result = await sync_mailbox(scoped, _client(handler, session=scoped), mailbox)
        assert await count(
            scoped,
            AuditLog,
            tenant_id=tenant_id,
            action="external_call",
        ) == len(handler.calls)  # type: ignore[attr-defined]

    assert result.failed
    # A 4xx is never retried: one call, immediate failure.
    assert len(handler.calls) == 1  # type: ignore[attr-defined]
    async with with_tenant(db, tenant_id) as scoped:
        stored = await scoped.get(MailboxConnection, mailbox_id)
    assert stored is not None
    assert stored.status == MailboxStatus.ERROR.value
    assert stored.last_error is not None
