"""Fault-injection proofs for POST /documents: HEAD retries are safe and idempotent."""

import hashlib
import os
from collections.abc import Callable
from uuid import uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.integrations.storage import Storage, get_storage
from app.models.audit import AuditLog
from app.models.document import Document
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession
from tests.security.faults import Timeout, count, freeze_backoff, script_s3

FIXTURE_PDF = b"%PDF-1.4\nretry proof fixture\n%%EOF\n"
_SHA256 = hashlib.sha256(FIXTURE_PDF).hexdigest()


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Retry {label} {suffix}",
        auth_org_id=f"retry-{label}-{suffix}",
        slug=f"retry-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


@pytest.fixture
def storage(app: FastAPI) -> Storage:
    client_storage = Storage(
        endpoint=os.environ.get("STORAGE_ENDPOINT", "http://localhost:9000"),
        bucket=os.environ.get("STORAGE_BUCKET", "apron-test"),
        access_key=os.environ.get("STORAGE_ACCESS_KEY", "apron"),
        secret_key=os.environ.get("STORAGE_SECRET_KEY", "apronapron"),
    )
    app.dependency_overrides[get_storage] = lambda: client_storage
    return client_storage


@pytest.mark.gate
@pytest.mark.asyncio
async def test_finalize_after_timeout_creates_one_document(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A HEAD that times out is retried within the call; a client-level retry
    of the whole request is still idempotent on top of that."""

    freeze_backoff(monkeypatch)
    tenant = await _tenant(db, "timeout")
    key = f"t/{tenant.id}/doc/{uuid4()}/quote.pdf"
    storage.put_bytes(key, FIXTURE_PDF, "application/pdf")
    calls = script_s3(storage, "HeadObject", [Timeout])
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    body = {"storage_key": key, "filename": "quote.pdf"}

    first = await client.post("/documents", json=body, headers=headers)
    second = await client.post("/documents", json=body, headers=headers)

    assert first.status_code == 201, first.text
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"]
    # The scripted timeout, its successful retry, and the replayed request.
    assert len(calls) == 3
    async with with_tenant(db, tenant.id):
        assert await count(db, Document, tenant_id=tenant.id, sha256=_SHA256) == 1
        assert await count(db, AuditLog, tenant_id=tenant.id, action="external_call") == len(calls)


@pytest.mark.gate
@pytest.mark.asyncio
async def test_head_503_then_200_one_row(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    freeze_backoff(monkeypatch)
    tenant = await _tenant(db, "fivethree")
    key = f"t/{tenant.id}/doc/{uuid4()}/quote.pdf"
    storage.put_bytes(key, FIXTURE_PDF, "application/pdf")
    calls = script_s3(storage, "HeadObject", [503])
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    response = await client.post(
        "/documents",
        json={"storage_key": key, "filename": "quote.pdf"},
        headers=headers,
    )

    assert response.status_code == 201, response.text
    assert len(calls) == 2
    async with with_tenant(db, tenant.id):
        assert await count(db, Document, tenant_id=tenant.id, sha256=_SHA256) == 1
        assert await count(db, AuditLog, tenant_id=tenant.id, action="external_call") == len(calls)
