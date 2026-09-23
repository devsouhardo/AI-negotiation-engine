"""Fault-injection helpers shared by the retry and idempotency proofs.

Every helper here scripts a transport, never a client method: an httpx
handler for Nylas (and any other httpx-based client), a botocore
``before-send`` hook for S3 (boto3 has no httpx-style transport seam, so this
is its closest equivalent -- it runs below ``head_object``/``put_object``,
never replacing them). Both let a real client's real retry-worthy code path
run against a scripted sequence of failures and a final success.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import httpx
from botocore.awsrequest import AWSResponse  # type: ignore[import-untyped]
from botocore.exceptions import ConnectTimeoutError  # type: ignore[import-untyped]
from sqlalchemy import func, select

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    import pytest
    from app.integrations.storage import Storage
    from sqlalchemy.ext.asyncio import AsyncSession

__all__ = [
    "Timeout",
    "count",
    "freeze_backoff",
    "script_responses",
    "script_s3",
]


class Timeout:
    """Marker effect: this step raises a connect timeout instead of responding."""


Effect = type[Timeout] | int | tuple[int, dict[str, Any]]


def script_responses(
    effects: Sequence[Effect],
    *,
    ok_body: dict[str, Any] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    """Build an httpx.MockTransport handler serving ``effects`` in order.

    Each effect is ``Timeout`` (raises ``httpx.ConnectTimeout``), a bare int
    status code (served with ``ok_body`` or ``{}`` as its JSON body), or an
    ``(status, body)`` pair. Once ``effects`` runs out the last one repeats.
    The handler carries ``.calls``, every request it actually saw, so a test
    asserts the real transport attempt count instead of trusting the retry
    layer's own bookkeeping.
    """

    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        index = min(len(calls) - 1, len(effects) - 1)
        effect = effects[index]
        if effect is Timeout:
            raise httpx.ConnectTimeout("scripted timeout", request=request)
        if isinstance(effect, tuple):
            status, body = effect
            return httpx.Response(status, json=body, request=request)
        return httpx.Response(cast("int", effect), json=ok_body or {}, request=request)

    handler.calls = calls  # type: ignore[attr-defined]
    return handler


class _RawBody:
    """Minimal stand-in for botocore's streaming response body."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    def stream(self, **_: object) -> Any:
        yield self._data


def script_s3(
    storage: Storage,
    operation: str,
    effects: Sequence[type[Timeout] | int],
    *,
    before_effect: Callable[[int], None] | None = None,
) -> list[str]:
    """Register a ``before-send`` hook on one S3 ``operation`` (e.g. ``"HeadObject"``).

    ``Storage`` always configures its boto3 client with
    ``retries={"max_attempts": 0}``, so botocore never retries on its own:
    every Python-level call to the wrapped method reaches this hook exactly
    once, and any retrying a test observes is app.integrations.retry's, not
    botocore's. ``effects`` are served in order and the last one repeats once
    exhausted; a non-Timeout int is returned as a bare status with an empty
    body (only used here to script a transient failure, never the real
    success response -- let that one fall through to the real backend by
    stopping the effects list one short of the real call count).

    Returns the list of request URLs this hook appends to as calls arrive.
    """

    calls: list[str] = []

    def before_send(request: Any, **_: object) -> AWSResponse | None:
        calls.append(str(request.url))
        index = len(calls) - 1
        if before_effect is not None:
            before_effect(len(calls))
        if index >= len(effects):
            return None  # let the real request through
        effect = effects[index]
        if effect is Timeout:
            raise ConnectTimeoutError(endpoint_url=str(request.url))
        return AWSResponse(str(request.url), cast("int", effect), {}, _RawBody(b""))

    client = storage.boto_client
    client.meta.events.register(f"before-send.s3.{operation}", before_send)  # type: ignore[attr-defined]
    return calls


class Backoff:
    """Records every delay ``retry_async`` asked to sleep for, without sleeping."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    async def sleep(self, seconds: float) -> None:
        self.delays.append(seconds)


def freeze_backoff(monkeypatch: pytest.MonkeyPatch) -> Backoff:
    """Patch the one shared retry helper's sleep so no test waits on real backoff."""

    backoff = Backoff()
    monkeypatch.setattr("app.integrations.retry.asyncio.sleep", backoff.sleep)
    return backoff


async def count(session: AsyncSession, table: type[Any], **where: object) -> int:
    """Row count for ``table``, filtered by equality on each ``where`` column."""

    statement = select(func.count()).select_from(table)
    for key, value in where.items():
        statement = statement.where(getattr(table, key) == value)
    result = await session.scalar(statement)
    return int(result or 0)
