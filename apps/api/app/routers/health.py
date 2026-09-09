from importlib import import_module
from typing import Annotated, Protocol, cast

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.schemas.health import HealthResponse, ReadyResponse

router = APIRouter(tags=["probes"], include_in_schema=False)


class _Connection(Protocol):
    async def execute(self, statement: str) -> str: ...

    async def close(self) -> None: ...


class _Asyncpg(Protocol):
    async def connect(self, dsn: str, **kwargs: object) -> _Connection: ...


asyncpg = cast("_Asyncpg", import_module("asyncpg"))


@router.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/readyz", response_model=ReadyResponse)
async def readyz(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ReadyResponse | JSONResponse:
    connection: _Connection | None = None
    try:
        connection = await asyncpg.connect(str(settings.DATABASE_URL), timeout=2)
        await connection.execute("SELECT 1")
        return ReadyResponse(status="ok", database="ok")
    except Exception:
        return JSONResponse(
            status_code=503,
            content=ReadyResponse(status="degraded", database="unreachable").model_dump(),
        )
    finally:
        if connection is not None:
            try:
                await connection.close()
            except Exception:
                connection = None
