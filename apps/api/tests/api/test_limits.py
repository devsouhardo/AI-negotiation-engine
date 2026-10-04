"""Body-size limits, the Postgres-backed rate limiter, and the CORS allowlist.

The first two tests exercise ``BodySizeLimitMiddleware`` directly over a bare
ASGI scope/receive/send: no route or database is needed to prove a
``Content-Length`` preflight check, so going through the full app would only
add noise. The remaining four need a real app, client and database, since
they prove behavior of the rate limiter's Postgres-backed token bucket and
the CORS allowlist wired into ``app.main``.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import cast
from uuid import uuid4

import httpx
import pytest
from app.config import Settings
from app.middleware.limits import BodySizeLimitMiddleware
from app.models.rate_limit import RateLimit
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool
from starlette.types import Message, Receive, Scope, Send

AuthHeaders = Callable[..., dict[str, str]]


class _Recorder:
    """Collects everything an ASGI app sends, for assertions."""

    def __init__(self) -> None:
        self.messages: list[Message] = []

    async def __call__(self, message: Message) -> None:
        self.messages.append(message)

    @property
    def status(self) -> int | None:
        for message in self.messages:
            if message["type"] == "http.response.start":
                return cast("int", message["status"])
        return None

    @property
    def body(self) -> bytes:
        return b"".join(
            cast("bytes", message.get("body", b""))
            for message in self.messages
            if message["type"] == "http.response.body"
        )


def _receive_nothing() -> Receive:
    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    return receive


def _scope(*, path: str, content_length: int) -> Scope:
    return {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": [(b"content-length", str(content_length).encode())],
    }


async def test_413_on_oversize_body_with_type() -> None:
    called = False

    async def inner_app(scope: Scope, receive: Receive, send: Send) -> None:
        nonlocal called
        called = True

    middleware = BodySizeLimitMiddleware(inner_app)
    recorder = _Recorder()

    await middleware(
        _scope(path="/purchase-requests", content_length=2 * 1024 * 1024),
        _receive_nothing(),
        recorder,
    )

    assert called is False
    assert recorder.status == 413
    payload = json.loads(recorder.body)
    assert payload["type"] == "payload_too_large"


async def test_ingest_route_allows_26mb() -> None:
    called = False

    async def inner_app(scope: Scope, receive: Receive, send: Send) -> None:
        nonlocal called
        called = True
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    middleware = BodySizeLimitMiddleware(inner_app)
    recorder = _Recorder()

    await middleware(
        _scope(path="/ingest/email", content_length=26 * 1024 * 1024 - 1),
        _receive_nothing(),
        recorder,
    )

    assert called is True
    assert recorder.status == 200


async def _seed_empty_bucket(engine: AsyncEngine, bucket_key: str) -> None:
    """Write a bucket with zero tokens, so its very next request is denied."""

    async with AsyncSession(bind=engine, expire_on_commit=False) as session:
        session.add(RateLimit(bucket_key=bucket_key, tokens=Decimal(0)))
        await session.commit()


async def test_429_per_tenant_with_retry_after(
    client: httpx.AsyncClient, app: FastAPI, auth_headers: AuthHeaders
) -> None:
    tenant_id = uuid4()
    org_id = f"org_{tenant_id.hex[:12]}"
    await _seed_empty_bucket(app.state.rate_limit_engine, f"tenant:{org_id}")

    response = await client.get("/me", headers=auth_headers(tenant_id, "admin", org_id=org_id))

    assert response.status_code == 429
    assert response.json()["type"] == "rate_limited"
    assert "Retry-After" in response.headers


async def test_tenant_bucket_holds_3000_per_minute(
    client: httpx.AsyncClient, app: FastAPI, auth_headers: AuthHeaders
) -> None:
    """A tenant's bucket refills to 3,000 tokens, not 600 (issue 557).

    Instead of firing thousands of real requests, seed the bucket as last
    touched an hour ago: the refill clamps at capacity, so after one request
    the row holds exactly capacity minus one. 2,999 left means 50 buyers at
    one request per second (well over 600 a minute) never see a 429; a
    drained bucket still 429s (``test_429_per_tenant_with_retry_after``).
    """

    tenant_id = uuid4()
    org_id = f"org_{tenant_id.hex[:12]}"
    bucket_key = f"tenant:{org_id}"
    engine = app.state.rate_limit_engine
    async with AsyncSession(bind=engine, expire_on_commit=False) as session:
        session.add(
            RateLimit(
                bucket_key=bucket_key,
                tokens=Decimal(0),
                updated_at=datetime.now(UTC) - timedelta(hours=1),
            )
        )
        await session.commit()

    response = await client.get("/me", headers=auth_headers(tenant_id, "admin", org_id=org_id))

    assert response.status_code != 429
    async with AsyncSession(bind=engine) as session:
        tokens = await session.scalar(
            select(RateLimit.tokens).where(RateLimit.bucket_key == bucket_key)
        )
    assert tokens == Decimal(2999)


async def test_429_per_ip_unauthenticated(app: FastAPI) -> None:
    await _seed_empty_bucket(app.state.rate_limit_engine, "ip:203.0.113.7")
    transport = httpx.ASGITransport(app=app, client=("203.0.113.7", 12345))

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as scoped_client:
        response = await scoped_client.get("/openapi.json")

    assert response.status_code == 429
    assert response.json()["type"] == "rate_limited"
    assert "Retry-After" in response.headers


async def test_cors_rejects_unknown_origin(client: httpx.AsyncClient, settings: Settings) -> None:
    staging = await client.options(
        "/me",
        headers={
            "Origin": settings.WEB_STAGING_BASE_URL or "",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert staging.status_code == 200
    assert staging.headers["access-control-allow-origin"] == settings.WEB_STAGING_BASE_URL

    response = await client.options(
        "/me",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


async def test_rate_limiter_fails_open_on_db_error(
    client: httpx.AsyncClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Nothing listens on localhost:1 (a privileged port apron_app cannot
    # bind), so connecting fails fast with a real driver-level error instead
    # of an artificial mock -- the same class of failure a live outage would
    # produce.
    broken_engine = create_async_engine(
        "postgresql+asyncpg://apron:apron@localhost:1/nonexistent", poolclass=NullPool
    )
    monkeypatch.setattr(app.state, "rate_limit_engine", broken_engine)

    try:
        response = await client.get("/openapi.json")
    finally:
        await broken_engine.dispose()

    assert response.status_code == 200


COVERS = [
    "GET /me",
]
