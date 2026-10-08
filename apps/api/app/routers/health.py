from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.db.engine import get_engine
from app.integrations.storage import get_storage
from app.schemas.health import HealthResponse, ReadyResponse

router = APIRouter(tags=["probes"], include_in_schema=False)

Check = Literal["ok", "unreachable"]
_HTTP_OK = 200


@router.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    return HealthResponse(status="ok")


async def _database(engine: AsyncEngine) -> Check:
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:
        return "unreachable"
    return "ok"


async def _storage(settings: Settings) -> Check:
    # A HEAD on a key that never exists: 404 means the bucket and credentials work.
    try:
        await run_in_threadpool(get_storage(settings).head, "readyz/probe")
    except Exception:
        return "unreachable"
    return "ok"


async def _auth(settings: Settings, transport: httpx.AsyncBaseTransport | None) -> Check:
    try:
        async with httpx.AsyncClient(transport=transport, timeout=3) as client:
            response = await client.get(settings.AUTH_JWKS_URL)
    except httpx.HTTPError:
        return "unreachable"
    return "ok" if response.status_code == _HTTP_OK else "unreachable"


@router.get("/readyz", response_model=ReadyResponse, response_model_exclude_none=True)
async def readyz(
    request: Request,
    engine: Annotated[AsyncEngine, Depends(get_engine)],
    settings: Annotated[Settings, Depends(get_settings)],
    deep: bool = False,
) -> ReadyResponse | JSONResponse:
    """The database; with ``?deep=1`` also storage and the auth service's JWKS (#658).

    The container healthcheck polls the cheap default every 10 s; the external
    monitor (infra/email-worker/src/monitor.ts) asks for the deep one.
    """

    ready = ReadyResponse(status="ok", database=await _database(engine))
    if deep:
        ready.storage = await _storage(settings)
        ready.auth = await _auth(settings, getattr(request.app.state, "jwks_transport", None))
    if "unreachable" in (ready.database, ready.storage, ready.auth):
        ready.status = "degraded"
        return JSONResponse(status_code=503, content=ready.model_dump(exclude_none=True))
    return ready
