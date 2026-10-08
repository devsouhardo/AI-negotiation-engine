"""API tests for POST /ingest/email: HMAC auth, tenant resolution, dedup."""

import hashlib
import hmac
import os
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from app.config import Settings
from app.db.tenant import with_tenant
from app.integrations.email_inbound import MAX_EMAIL_BYTES
from app.integrations.storage import Storage
from app.models.audit import AuditLog
from app.models.document import Document
from app.models.job import Job
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

FIXTURES = Path(__file__).parents[1] / "fixtures" / "eml"
DIRECT_EML = (FIXTURES / "direct.eml").read_bytes()
NO_MESSAGE_ID_EML = (FIXTURES / "no_message_id.eml").read_bytes()
DUPLICATE_EML = (FIXTURES / "duplicate.eml").read_bytes()


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Ingest {label} {suffix}",
        auth_org_id=f"ingest-{label}-{suffix}",
        slug=f"ingest-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


def _recipient(tenant: Tenant, settings: Settings) -> str:
    return f"in+{tenant.ingest_key}@{settings.INBOUND_EMAIL_DOMAIN}"


def _sign(body: bytes, settings: Settings) -> str:
    secret = settings.INBOUND_EMAIL_HMAC_SECRET.get_secret_value()
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


async def _post_email(
    client: httpx.AsyncClient,
    *,
    recipient: str,
    raw: bytes,
    signature: str,
    filename: str = "message.eml",
) -> httpx.Response:
    return await client.post(
        "/ingest/email",
        data={"recipient": recipient},
        files={"raw": (filename, raw, "message/rfc822")},
        headers={"X-Ingest-Signature": signature},
    )


@pytest.fixture
def storage() -> Storage:
    return Storage(
        endpoint=os.environ.get("STORAGE_ENDPOINT", "http://localhost:9000"),
        bucket=os.environ.get("STORAGE_BUCKET", "apron-test"),
        access_key=os.environ.get("STORAGE_ACCESS_KEY", "apron"),
        secret_key=os.environ.get("STORAGE_SECRET_KEY", "apronapron"),
    )


@pytest.mark.gate
@pytest.mark.asyncio
async def test_happy_path_creates_document_and_job(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    storage: Storage,
) -> None:
    tenant = await _tenant(db, "happy")
    recipient = _recipient(tenant, settings)

    response = await _post_email(
        client,
        recipient=recipient,
        raw=DIRECT_EML,
        signature=_sign(DIRECT_EML, settings),
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["duplicate"] is False
    document_id = body["document_id"]

    async with with_tenant(db, tenant.id):
        document = await db.scalar(select(Document).where(Document.id == document_id))
        assert document is not None
        assert document.tenant_id == tenant.id
        assert document.kind == "email"
        assert document.status == "received"
        assert document.source == "email"
        assert document.mime == "message/rfc822"
        assert document.message_id == "<quote-2026-0915-001@harborfresh.example.com>"
        assert document.filename == f"{document.message_id}.eml"
        assert document.sha256 == hashlib.sha256(DIRECT_EML).hexdigest()
        assert document.meta["recipient"] == recipient
        assert "harborfresh.example.com" in str(document.meta["header_from"])
        assert document.meta["subject"] == "Re: Quote for chicken breast pallets"

        job = await db.scalar(
            select(Job).where(Job.idempotency_key == f"parse_document:{document_id}")
        )
        assert job is not None
        assert job.name == "parse_document"

        audit_row = await db.scalar(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant.id,
                AuditLog.action == "email.ingested",
                AuditLog.entity_id == document.id,
            )
        )
        assert audit_row is not None
        assert audit_row.actor_type == "system"

        object_info = storage.head(document.storage_key)
        assert object_info is not None
        assert object_info.size == len(DIRECT_EML)


@pytest.mark.asyncio
async def test_bad_signature_401(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
) -> None:
    tenant = await _tenant(db, "badsig")
    recipient = _recipient(tenant, settings)

    response = await _post_email(
        client,
        recipient=recipient,
        raw=DIRECT_EML,
        signature=_sign(DIRECT_EML, settings) + "00",
    )

    assert response.status_code == 401
    assert response.json()["type"] == "invalid_signature"

    async with with_tenant(db, tenant.id):
        count = await db.scalar(
            select(func.count()).select_from(Document).where(Document.tenant_id == tenant.id)
        )
        assert count == 0


@pytest.mark.asyncio
async def test_unknown_ingest_key_404(
    client: httpx.AsyncClient,
    settings: Settings,
) -> None:
    recipient = f"in+doesnotexist00000000@{settings.INBOUND_EMAIL_DOMAIN}"

    response = await _post_email(
        client,
        recipient=recipient,
        raw=DIRECT_EML,
        signature=_sign(DIRECT_EML, settings),
    )

    assert response.status_code == 404
    assert response.json()["type"] == "unknown_ingest_key"


@pytest.mark.asyncio
async def test_wrong_domain_404(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
) -> None:
    tenant = await _tenant(db, "wrongdomain")
    recipient = f"in+{tenant.ingest_key}@evil.example.com"

    response = await _post_email(
        client,
        recipient=recipient,
        raw=DIRECT_EML,
        signature=_sign(DIRECT_EML, settings),
    )

    assert response.status_code == 404
    assert response.json()["type"] == "unknown_ingest_key"


@pytest.mark.asyncio
async def test_duplicate_message_id_returns_200_same_document(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
) -> None:
    tenant = await _tenant(db, "dup")
    recipient = _recipient(tenant, settings)

    first = await _post_email(
        client,
        recipient=recipient,
        raw=DIRECT_EML,
        signature=_sign(DIRECT_EML, settings),
    )
    second = await _post_email(
        client,
        recipient=recipient,
        raw=DUPLICATE_EML,
        signature=_sign(DUPLICATE_EML, settings),
    )

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["document_id"] == first.json()["document_id"]

    async with with_tenant(db, tenant.id):
        count = await db.scalar(
            select(func.count()).select_from(Document).where(Document.tenant_id == tenant.id)
        )
        assert count == 1


@pytest.mark.asyncio
async def test_signed_ingest_burst_from_one_ip_is_not_rate_limited(
    app: FastAPI,
    db: AsyncSession,
    settings: Settings,
) -> None:
    # Issue 556: Cloudflare forwards supplier mail from one egress IP; the
    # HMAC-signed ingest route must not share the 60/min unauthenticated bucket.
    tenant = await _tenant(db, "burst")
    recipient = _recipient(tenant, settings)
    signature = _sign(DIRECT_EML, settings)
    transport = httpx.ASGITransport(app=app, client=("198.51.100.56", 12345))

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as one_ip:
        statuses = [
            (
                await _post_email(one_ip, recipient=recipient, raw=DIRECT_EML, signature=signature)
            ).status_code
            for _ in range(100)
        ]

    assert statuses[0] == 201
    assert set(statuses[1:]) == {200}


@pytest.mark.asyncio
async def test_same_message_id_other_tenant_creates_second_document(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
) -> None:
    tenant_a = await _tenant(db, "tenanta")
    tenant_b = await _tenant(db, "tenantb")

    response_a = await _post_email(
        client,
        recipient=_recipient(tenant_a, settings),
        raw=DIRECT_EML,
        signature=_sign(DIRECT_EML, settings),
    )
    response_b = await _post_email(
        client,
        recipient=_recipient(tenant_b, settings),
        raw=DIRECT_EML,
        signature=_sign(DIRECT_EML, settings),
    )

    assert response_a.status_code == 201
    assert response_b.status_code == 201
    assert response_a.json()["duplicate"] is False
    assert response_b.json()["duplicate"] is False
    assert response_a.json()["document_id"] != response_b.json()["document_id"]


@pytest.mark.asyncio
async def test_missing_message_id_uses_sha_surrogate(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
) -> None:
    tenant = await _tenant(db, "nomsgid")
    recipient = _recipient(tenant, settings)

    response = await _post_email(
        client,
        recipient=recipient,
        raw=NO_MESSAGE_ID_EML,
        signature=_sign(NO_MESSAGE_ID_EML, settings),
    )

    assert response.status_code == 201
    document_id = response.json()["document_id"]
    expected_message_id = f"sha256:{hashlib.sha256(NO_MESSAGE_ID_EML).hexdigest()}"

    async with with_tenant(db, tenant.id):
        document = await db.scalar(select(Document).where(Document.id == document_id))
        assert document is not None
        assert document.message_id == expected_message_id
        assert document.meta["message_id_missing"] is True


@pytest.mark.asyncio
async def test_oversize_413(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
) -> None:
    tenant = await _tenant(db, "oversize")
    recipient = _recipient(tenant, settings)
    oversized = b"x" * (MAX_EMAIL_BYTES + 1)

    response = await _post_email(
        client,
        recipient=recipient,
        raw=oversized,
        signature=_sign(oversized, settings),
    )

    assert response.status_code == 413
    assert response.json()["type"] == "payload_too_large"


@pytest.mark.gate
@pytest.mark.asyncio
async def test_from_header_never_used_for_tenant(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
) -> None:
    tenant_a = await _tenant(db, "fromreal")
    tenant_b = await _tenant(db, "fromhostile")
    hostile_from = f"in+{tenant_b.ingest_key}@{settings.INBOUND_EMAIL_DOMAIN}"
    hostile_raw = (
        f"From: {hostile_from}\r\n"
        f"To: {_recipient(tenant_a, settings)}\r\n"
        "Subject: hostile from header\r\n"
        "Message-ID: <hostile@attacker.example.com>\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "This message claims to be from tenant B's own ingest address.\r\n"
    ).encode()

    response = await _post_email(
        client,
        recipient=_recipient(tenant_a, settings),
        raw=hostile_raw,
        signature=_sign(hostile_raw, settings),
    )

    assert response.status_code == 201
    document_id = response.json()["document_id"]

    async with with_tenant(db, tenant_a.id):
        document = await db.scalar(select(Document).where(Document.id == document_id))
        assert document is not None
        assert document.tenant_id == tenant_a.id
        assert document.meta["header_from"] == hostile_from

    async with with_tenant(db, tenant_b.id):
        count = await db.scalar(
            select(func.count()).select_from(Document).where(Document.tenant_id == tenant_b.id)
        )
        assert count == 0


@pytest.mark.asyncio
async def test_get_ingest_stats_unauthenticated_401(client: httpx.AsyncClient) -> None:
    response = await client.get("/ingest/stats")
    assert response.status_code == 401
    assert response.json()["type"] == "unauthenticated"


@pytest.mark.asyncio
async def test_get_ingest_stats_returns_counts_for_current_tenant(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    storage: Storage,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "stats")
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    # Initial stats should be 0
    response = await client.get("/ingest/stats", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["manual_forward_count_this_month"] == 0
    assert body["total_count_this_month"] == 0

    # Ingest an email
    ingest_res = await _post_email(
        client,
        recipient=_recipient(tenant, settings),
        raw=DIRECT_EML,
        signature=_sign(DIRECT_EML, settings),
    )
    assert ingest_res.status_code == 201

    # Ingest stats should reflect 1 email
    response_after = await client.get("/ingest/stats", headers=headers)
    assert response_after.status_code == 200
    body_after = response_after.json()
    assert body_after["manual_forward_count_this_month"] == 1
    assert body_after["email_count_this_month"] == 1
    assert body_after["total_count_this_month"] == 1


@pytest.mark.asyncio
async def test_buyer_reads_the_forwarding_address(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "address-buyer")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    response = await client.get("/ingest/address", headers=headers)

    assert response.status_code == 200
    assert response.json() == {"ingest_address": _recipient(tenant, settings)}


@pytest.mark.asyncio
async def test_buyer_cannot_change_the_forwarding_address(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "address-write")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    put = await client.put("/ingest/address", headers=headers, json={"ingest_address": "x@y.z"})
    patch = await client.put("/settings", headers=headers, json={"ingest_key": "attacker"})

    assert put.status_code == 405
    assert patch.status_code == 403


@pytest.mark.asyncio
async def test_get_ingest_address_unauthenticated_401(client: httpx.AsyncClient) -> None:
    response = await client.get("/ingest/address")
    assert response.status_code == 401


COVERS = [
    "GET /ingest/address",
    "GET /ingest/stats",
    "POST /ingest/email",
]
