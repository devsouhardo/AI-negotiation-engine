"""Unauthenticated, cheap operational counters for the Dokploy uptime check.

Reachable without a bearer token from two places only: the Docker network the
Dokploy stack runs its own containers on (identified by a private/loopback
client address, since nothing outside that network reaches this process
without going through a reverse proxy that would rewrite the source anyway),
or an external caller presenting ``X-Metrics-Token``.
"""

import hmac
import ipaddress
import time
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.session import get_session
from app.errors import Forbidden
from app.models.job import Job
from app.models.worker_heartbeat import WorkerHeartbeat

router = APIRouter(tags=["metrics"], include_in_schema=False)

_CACHE_SECONDS = 10.0
# No worker has ever reported a heartbeat: report an age large enough that any
# reasonable alert threshold treats a silent worker as down, rather than a
# small number that reads as healthy.
_NO_HEARTBEAT_SECONDS = 999_999


class MetricsLite(BaseModel):
    """The counters the alert rules poll (docs/runbooks/alerts.md)."""

    dead_jobs: int
    queued_jobs: int
    oldest_queued_seconds: int
    worker_last_seen_seconds: int
    requests_5m: int = 0
    server_errors_5m: int = 0


class _MetricsCache:
    __slots__ = ("body", "expires_at")

    def __init__(self) -> None:
        self.body: MetricsLite | None = None
        self.expires_at: float = 0.0


def _cache_for(request: Request) -> _MetricsCache:
    cache = getattr(request.app.state, "metrics_cache", None)
    if cache is None:
        cache = _MetricsCache()
        request.app.state.metrics_cache = cache
    return cache


def _is_internal(request: Request) -> bool:
    client = request.client
    if client is None:
        return False
    try:
        return ipaddress.ip_address(client.host).is_private
    except ValueError:
        return False


def _authorized(request: Request, settings: Settings) -> bool:
    if _is_internal(request):
        return True
    token = settings.METRICS_TOKEN
    if token is None:
        return False
    provided = request.headers.get("x-metrics-token")
    if not provided:
        return False
    return hmac.compare_digest(provided, token.get_secret_value())


async def _compute(session: AsyncSession) -> MetricsLite:
    now = datetime.now(UTC)
    dead_jobs = await session.scalar(
        select(func.count()).select_from(Job).where(Job.status == "dead")
    )
    queued_jobs = await session.scalar(
        select(func.count()).select_from(Job).where(Job.status == "queued")
    )
    oldest_queued_at = await session.scalar(
        select(func.min(Job.run_at)).where(Job.status == "queued")
    )
    oldest_queued_seconds = (
        0 if oldest_queued_at is None else max(0, int((now - oldest_queued_at).total_seconds()))
    )
    last_seen_at = await session.scalar(select(func.max(WorkerHeartbeat.last_seen_at)))
    worker_last_seen_seconds = (
        _NO_HEARTBEAT_SECONDS
        if last_seen_at is None
        else max(0, int((now - last_seen_at).total_seconds()))
    )
    return MetricsLite(
        dead_jobs=dead_jobs or 0,
        queued_jobs=queued_jobs or 0,
        oldest_queued_seconds=oldest_queued_seconds,
        worker_last_seen_seconds=worker_last_seen_seconds,
    )


@router.get("/metrics-lite", response_model=MetricsLite)
async def metrics_lite(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MetricsLite:
    """Report job counts, worker staleness and recent 5xx, cached for 10 seconds."""

    if not _authorized(request, settings):
        raise Forbidden("metrics-lite requires the Docker network or a valid X-Metrics-Token")

    cache = _cache_for(request)
    now = time.monotonic()
    if cache.body is not None and cache.expires_at > now:
        return cache.body

    requests_5m, server_errors_5m = request.app.state.recent_responses.totals()
    result = (await _compute(session)).model_copy(
        update={"requests_5m": requests_5m, "server_errors_5m": server_errors_5m}
    )
    cache.body = result
    cache.expires_at = now + _CACHE_SECONDS
    return result


__all__ = ["router"]
