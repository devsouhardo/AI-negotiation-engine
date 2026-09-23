"""Fault-injection proofs for inbound email: concurrent replays stay idempotent."""

import asyncio
import hashlib
import hmac
import os
from collections.abc import AsyncIterator, Callable
from threading import Event
from uuid import uuid4

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.integrations.storage import Storage
from app.models.audit import AuditLog
from app.models.document import Document
from app.models.job import Job
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from tests.security.faults import Timeout, count, freeze_backoff, script_s3


def _email(message_id: str) -> bytes:
    return (
        "From: supplier@example.test\r\n"
        "To: buyer@example.test\r\n"
        "Subject: Retry proof\r\n"
        f"Message-ID: {message_id}\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "A supplier quote for the retry proof.\r\n"
    ).encode()


def _recipient(tenant: Tenant, settings: Settings) -> str:
    return f"in+{tenant.ingest_key}@{settings.INBOUND_EMAIL_DOMAIN}"


def _signature(raw: bytes, settings: Settings) -> str:
    secret = settings.INBOUND_EMAIL_HMAC_SECRET.get_secret_value()
    digest = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


async def _post_email(
    client: httpx.AsyncClient, tenant: Tenant, raw: bytes, settings: Settings
) -> httpx.Response:
    return await client.post(
        "/ingest/email",
        data={"recipient": _recipient(tenant, settings)},
        files={"raw": ("message.eml", raw, "message/rfc822")},
        headers={"X-Ingest-Signature": _signature(raw, settings)},
    )


async def _tenant(engine: AsyncEngine, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Retry inbound {label} {suffix}",
        auth_org_id=f"retry-inbound-{label}-{suffix}",
        slug=f"retry-inbound-{label}-{suffix}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as session:
        session.add(tenant)
        await session.commit()
    return tenant


def _storage(settings: Settings) -> Storage:
    return Storage(
        endpoint=settings.STORAGE_ENDPOINT
        or os.environ.get("STORAGE_ENDPOINT", "http://localhost:9000"),
        bucket=settings.STORAGE_BUCKET or os.environ.get("STORAGE_BUCKET", "apron-test"),
        access_key=(
            settings.STORAGE_ACCESS_KEY.get_secret_value()
            if settings.STORAGE_ACCESS_KEY is not None
            else os.environ.get("STORAGE_ACCESS_KEY", "apron")
        ),
        secret_key=(
            settings.STORAGE_SECRET_KEY.get_secret_value()
            if settings.STORAGE_SECRET_KEY is not None
            else os.environ.get("STORAGE_SECRET_KEY", "apronapron")
        ),
    )


def _independent_request_sessions(
    engine: AsyncEngine,
) -> Callable[[], AsyncIterator[AsyncSession]]:
    async def dependency() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(bind=engine, expire_on_commit=False) as session:
            yield session

    return dependency


@pytest.mark.gate
@pytest.mark.asyncio
async def test_concurrent_duplicate_message_id_one_document(  # noqa: PLR0915
    app: FastAPI,
    client: httpx.AsyncClient,
    engine: AsyncEngine,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant = await _tenant(engine, "concurrent")
    message_id = f"<retry-{uuid4()}@example.test>"
    raw = _email(message_id)
    app.dependency_overrides[get_session] = _independent_request_sessions(engine)

    storage = _storage(settings)
    monkeypatch.setattr("app.integrations.email_inbound.get_storage", lambda _: storage)
    put_started = Event()
    release_put = Event()
    second_insert_started = asyncio.Event()
    document_inserts = 0

    def pause_first_put(attempt: int) -> None:
        if attempt == 1:
            put_started.set()
            if not release_put.wait(timeout=10):
                raise TimeoutError("second request did not reach its document insert")

    calls = script_s3(storage, "PutObject", [], before_effect=pause_first_put)

    def observe_document_insert(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        nonlocal document_inserts
        if statement.lstrip().lower().startswith("insert into document"):
            document_inserts += 1
            if document_inserts == 2:
                second_insert_started.set()

    event.listen(engine.sync_engine, "before_cursor_execute", observe_document_insert)

    async def release_after_the_second_insert() -> None:
        if not await asyncio.to_thread(put_started.wait, 5):
            raise AssertionError("the first inbound request never reached object storage")
        try:
            await asyncio.wait_for(second_insert_started.wait(), timeout=5)
        finally:
            release_put.set()

    try:
        first_task = asyncio.create_task(_post_email(client, tenant, raw, settings))
        second_task = asyncio.create_task(_post_email(client, tenant, raw, settings))
        first, second, _ = await asyncio.gather(
            first_task, second_task, release_after_the_second_insert()
        )
    finally:
        release_put.set()
        event.remove(engine.sync_engine, "before_cursor_execute", observe_document_insert)

    assert sorted([first.status_code, second.status_code]) == [200, 201]
    assert first.json()["document_id"] == second.json()["document_id"]
    assert {first.json()["duplicate"], second.json()["duplicate"]} == {False, True}
    assert first.json()["duplicate"] is (first.status_code == 200)
    assert second.json()["duplicate"] is (second.status_code == 200)
    assert len(calls) == 1

    async with (
        AsyncSession(bind=engine, expire_on_commit=False) as session,
        with_tenant(session, tenant.id) as scoped,
    ):
        document = await scoped.scalar(
            select(Document).where(
                Document.tenant_id == tenant.id,
                Document.message_id == message_id,
            )
        )
        assert document is not None
        assert await count(scoped, Document, tenant_id=tenant.id) == 1
        assert await count(scoped, Job, tenant_id=tenant.id, name="parse_document") == 1
        assert await count(scoped, AuditLog, tenant_id=tenant.id, action="external_call") == len(
            calls
        )


@pytest.mark.gate
@pytest.mark.asyncio
async def test_audit_rows_match_attempts(
    app: FastAPI,
    client: httpx.AsyncClient,
    engine: AsyncEngine,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    freeze_backoff(monkeypatch)
    tenant = await _tenant(engine, "audit")
    raw = _email(f"<retry-{uuid4()}@example.test>")
    app.dependency_overrides[get_session] = _independent_request_sessions(engine)

    storage = _storage(settings)
    monkeypatch.setattr("app.integrations.email_inbound.get_storage", lambda _: storage)
    calls = script_s3(storage, "PutObject", [Timeout])

    response = await _post_email(client, tenant, raw, settings)

    assert response.status_code == 201, response.text
    assert response.json()["duplicate"] is False
    assert len(calls) == 2
    async with (
        AsyncSession(bind=engine, expire_on_commit=False) as session,
        with_tenant(session, tenant.id) as scoped,
    ):
        assert await count(scoped, Document, tenant_id=tenant.id) == 1
        assert await count(scoped, AuditLog, tenant_id=tenant.id, action="external_call") == len(
            calls
        )
