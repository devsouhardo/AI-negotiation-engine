"""Body-size and rate-limit ASGI middleware (issue 279).

Both are pure ASGI middleware, matching ``app.middleware.request_id``: they
run outside FastAPI's dependency-injection system, ahead of routing, so a
rejected request never reaches a route handler or opens a database session
through the ordinary ``get_session``/``tenant_session`` path.
"""

from decimal import Decimal
from math import ceil
from typing import cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.auth.jwt import (
    VERIFIED_CLAIMS_SCOPE_KEY,
    RequestTokenVerification,
    TokenVerificationError,
    verify_token,
)
from app.config import Settings
from app.db.base import uuid7
from app.errors import problem_response
from app.integrations.email_inbound import MAX_EMAIL_BYTES
from app.logging import get_logger
from app.schemas.problem import ProblemDetails

__all__ = ["BodySizeLimitMiddleware", "RateLimitMiddleware"]

# Body size limits (issue 279): uploads never pass through the API (#190),
# presigned PUTs go straight to storage, so these all stay small. /ingest/email
# is the one route that receives a whole raw MIME message; its cap matches
# app.integrations.email_inbound.MAX_EMAIL_BYTES so the two checks agree.
_DEFAULT_BODY_LIMIT = 1 * 1024 * 1024
_IMPORTS_FINALIZE_BODY_LIMIT = 64 * 1024
_INGEST_EMAIL_PATH = "/ingest/email"
_IMPORTS_FINALIZE_PATH = "/imports"

# No rate limit on the Dokploy uptime probes, nor on /ingest/email: it is HMAC
# authenticated, and the email worker forwards every supplier from a few
# Cloudflare egress IPs, so a per-IP bucket would delay or bounce real mail (#556).
_RATE_LIMIT_EXEMPT_PATHS = frozenset({"/healthz", "/readyz", _INGEST_EMAIL_PATH})

# Token-bucket defaults (issue 279): 3,000 requests/minute per authenticated
# tenant, 60/minute per unauthenticated client IP. The tenant bucket was 600
# until issue 557: 50 concurrent buyers at one request per second each got
# 98% 429s, so it now covers that pilot load. A code constant on purpose: a
# setting would need a new Doppler prd name for every compose ${VAR}.
_TENANT_CAPACITY = Decimal(3000)
_TENANT_WINDOW_SECONDS = Decimal(60)
_IP_CAPACITY = Decimal(60)
_IP_WINDOW_SECONDS = Decimal(60)


def _body_limit_for(path: str) -> int:
    if path == _INGEST_EMAIL_PATH:
        return MAX_EMAIL_BYTES
    if path == _IMPORTS_FINALIZE_PATH:
        return _IMPORTS_FINALIZE_BODY_LIMIT
    return _DEFAULT_BODY_LIMIT


def _content_length(headers: list[tuple[bytes, bytes]]) -> int | None:
    for name, value in headers:
        if name.lower() != b"content-length":
            continue
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _client_ip(scope: Scope) -> str:
    client = scope.get("client")
    if isinstance(client, tuple) and client:
        return str(client[0])
    return "unknown"


def _bearer_token(headers: list[tuple[bytes, bytes]]) -> str | None:
    for name, value in headers:
        if name.lower() != b"authorization":
            continue
        try:
            raw = value.decode("ascii")
        except UnicodeDecodeError:
            return None
        scheme, separator, token = raw.partition(" ")
        if scheme.lower() != "bearer" or not separator or not token:
            return None
        return token
    return None


async def _send_problem(  # noqa: PLR0913 -- every keyword is a distinct problem-details field
    scope: Scope,
    receive: Receive,
    send: Send,
    *,
    status: int,
    type_: str,
    title: str,
    detail: str,
    headers: dict[str, str] | None = None,
) -> None:
    problem = ProblemDetails(type=type_, title=title, status=status, detail=detail)
    response = problem_response(problem, headers=headers)
    await response(scope, receive, send)


class _BodyTooLargeError(Exception):
    """Raised by the wrapped ``receive`` once the streamed body exceeds its limit."""

    def __init__(self, limit: int) -> None:
        super().__init__(f"body exceeds {limit} bytes")
        self.limit = limit


class BodySizeLimitMiddleware:
    """Reject an oversize request body with 413 problem details before routing.

    A ``Content-Length`` over the route's limit is rejected up front, without
    ever calling the inner app. As defense against a client that omits
    ``Content-Length`` (or lies about it) while streaming a chunked body, the
    ``receive`` callable handed to the inner app also counts bytes as they
    arrive and aborts once the same limit is crossed.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        limit = _body_limit_for(path)
        headers = cast("list[tuple[bytes, bytes]]", scope.get("headers", []))
        content_length = _content_length(headers)
        if content_length is not None and content_length > limit:
            await self._reject(scope, receive, send, limit)
            return

        seen = 0
        started = False

        async def guarded_receive() -> Message:
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(cast("bytes", message.get("body", b"")))
                if seen > limit:
                    raise _BodyTooLargeError(limit)
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, guarded_receive, tracking_send)
        except _BodyTooLargeError as exc:
            # The inner app may have already committed to its own response
            # (sent http.response.start) before the streaming guard tripped;
            # ASGI allows only one response per request, so only react here
            # if nothing has gone out yet.
            if started:
                raise
            await self._reject(scope, receive, send, exc.limit)

    async def _reject(self, scope: Scope, receive: Receive, send: Send, limit: int) -> None:
        await _send_problem(
            scope,
            receive,
            send,
            status=413,
            type_="payload_too_large",
            title="Payload too large",
            detail=f"The request body exceeds this route's {limit}-byte limit",
        )


_UPSERT_AND_REFILL = text(
    """
    INSERT INTO rate_limit (id, bucket_key, tokens, updated_at)
    VALUES (:id, :bucket_key, :capacity, now())
    ON CONFLICT (bucket_key) DO UPDATE SET
        tokens = LEAST(
            :capacity,
            rate_limit.tokens
                + EXTRACT(EPOCH FROM (now() - rate_limit.updated_at)) * :refill_per_second
        ),
        updated_at = now()
    RETURNING tokens
    """
)

_CONSUME = text("UPDATE rate_limit SET tokens = tokens - 1 WHERE bucket_key = :bucket_key")


async def _consume_token(
    engine: AsyncEngine, key: str, capacity: Decimal, window_seconds: Decimal
) -> tuple[bool, int]:
    """Refill then try to take one token from ``key``'s bucket.

    Returns ``(allowed, retry_after_seconds)``. Refill and consumption happen
    in the same transaction as two statements against the same row, so the
    row's implicit lock between them keeps concurrent callers for the same
    key from double-spending the same token.
    """

    refill_per_second = capacity / window_seconds
    async with AsyncSession(bind=engine, expire_on_commit=False) as session:
        result = await session.execute(
            _UPSERT_AND_REFILL,
            {
                "id": uuid7(),
                "bucket_key": key,
                "capacity": capacity,
                "refill_per_second": refill_per_second,
            },
        )
        tokens = cast("Decimal", result.scalar_one())
        if tokens >= 1:
            await session.execute(_CONSUME, {"bucket_key": key})
            await session.commit()
            return True, 0
        await session.commit()
        if refill_per_second <= 0:
            retry_after = 1
        else:
            retry_after = max(1, ceil((1 - tokens) / refill_per_second))
        return False, retry_after


class RateLimitMiddleware:
    """Postgres-backed token-bucket limiter, keyed by tenant id or client IP.

    Best-effort and fail-open: a Postgres error while checking or updating a
    bucket is logged and the request is allowed through rather than 500ing or
    blocking, because for a pilot deployment availability beats strictness
    here (issue 279's "Do" section) -- a rate limiter that itself takes the
    API down on a database blip is worse than one that occasionally
    under-enforces.

    The bucket key comes from a bearer token verified the same way
    ``app.auth.principal.current_principal`` verifies it. An unsigned,
    expired, or otherwise invalid token falls back to IP-keying rather than
    trusting an unverified ``org_id`` claim: trusting it would let a forged
    token exhaust a real tenant's quota (golden rule 8 -- never resolve
    identity from unverified input) without ever needing a valid signature.
    """

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        if path in _RATE_LIMIT_EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return

        headers = cast("list[tuple[bytes, bytes]]", scope.get("headers", []))
        key, capacity, window_seconds, verified = await self._bucket_for(scope, headers)
        if verified is not None:
            scope.setdefault("state", {})[VERIFIED_CLAIMS_SCOPE_KEY] = verified

        try:
            engine = scope["app"].state.rate_limit_engine
            allowed, retry_after = await _consume_token(engine, key, capacity, window_seconds)
        except Exception:
            get_logger().warning(
                "rate limiter database error, failing open", bucket_key=key, exc_info=True
            )
            allowed, retry_after = True, 0

        if not allowed:
            await _send_problem(
                scope,
                receive,
                send,
                status=429,
                type_="rate_limited",
                title="Too many requests",
                detail="Rate limit exceeded",
                headers={"Retry-After": str(retry_after)},
            )
            return

        await self.app(scope, receive, send)

    async def _bucket_for(
        self, scope: Scope, headers: list[tuple[bytes, bytes]]
    ) -> tuple[str, Decimal, Decimal, RequestTokenVerification | None]:
        token = _bearer_token(headers)
        if token is not None:
            app_instance = scope["app"]
            cache = app_instance.state.jwks_cache
            transport = getattr(app_instance.state, "jwks_transport", None)
            try:
                claims = await verify_token(
                    token, settings=self.settings, cache=cache, transport=transport
                )
            except TokenVerificationError:
                verification = RequestTokenVerification(token, None)
                return (
                    f"ip:{_client_ip(scope)}",
                    _IP_CAPACITY,
                    _IP_WINDOW_SECONDS,
                    verification,
                )
            else:
                verified = RequestTokenVerification(token, claims)
                if claims.org_id is not None:
                    return (
                        f"tenant:{claims.org_id}",
                        _TENANT_CAPACITY,
                        _TENANT_WINDOW_SECONDS,
                        verified,
                    )
                return f"ip:{_client_ip(scope)}", _IP_CAPACITY, _IP_WINDOW_SECONDS, verified
        return f"ip:{_client_ip(scope)}", _IP_CAPACITY, _IP_WINDOW_SECONDS, None
