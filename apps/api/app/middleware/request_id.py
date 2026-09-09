"""Pure ASGI request-id and access-log middleware."""

import secrets
import time
import uuid
from typing import cast

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.logging import bind_request_id, clear_context, get_logger

_MAX_REQUEST_ID_LENGTH = 64


def _uuid7() -> str:
    timestamp_ms = int(time.time() * 1000) & ((1 << 48) - 1)
    random_bits = secrets.randbits(74)
    random_a = (random_bits >> 62) & 0xFFF
    random_b = random_bits & ((1 << 62) - 1)
    value = (timestamp_ms << 80) | (0x7 << 76) | (random_a << 64) | (0x2 << 62) | random_b
    return str(uuid.UUID(int=value))


def _client_request_id(scope: Scope) -> str | None:
    headers = cast("list[tuple[bytes, bytes]]", scope.get("headers", []))
    for name, value in headers:
        if name.lower() != b"x-request-id":
            continue
        try:
            candidate = value.decode("ascii")
        except UnicodeDecodeError:
            return None
        if 1 <= len(candidate) <= _MAX_REQUEST_ID_LENGTH and all(
            character.isalnum() or character in ".-_" for character in candidate
        ):
            return candidate
        try:
            uuid.UUID(candidate)
        except ValueError:
            return None
        return candidate
    return None


class RequestIdMiddleware:
    """Bind a validated request id and emit a single access log per request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _client_request_id(scope) or _uuid7()
        bind_request_id(request_id)
        state = scope.setdefault("state", {})
        if isinstance(state, dict):
            state["request_id"] = request_id

        status_code: int | None = None
        started = time.perf_counter()

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                start_message = cast("dict[str, object]", message)
                status_code = int(cast("int", start_message["status"]))
                headers = list(cast("list[tuple[bytes, bytes]]", start_message.get("headers", [])))
                headers = [
                    (name, value) for name, value in headers if name.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                start_message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            path = str(scope.get("path", ""))
            if path not in {"/healthz", "/readyz"}:
                get_logger().info(
                    "request completed",
                    method=str(scope.get("method", "")),
                    path=path,
                    status=status_code if status_code is not None else 500,
                    duration_ms=round((time.perf_counter() - started) * 1000, 3),
                )
            clear_context()
