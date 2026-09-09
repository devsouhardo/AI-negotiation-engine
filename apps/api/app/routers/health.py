from typing import Annotated

# asyncpg does not publish type information.
import asyncpg  # type: ignore[import-untyped]
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.schemas.health import HealthResponse, ReadyResponse

router = APIRouter(tags=["probes"], include_in_schema=False)


@router.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/readyz", response_model=ReadyResponse)
async def readyz(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ReadyResponse | JSONResponse:
    connection: asyncpg.Connection | None = None
    try:
        connection = await asyncpg.connect(str(settings.DATABASE_URL), timeout=2)
        await connection.execute("SELECT 1")
        return ReadyResponse(status="ok", database="ok")
    except Exception:  # noqa: BLE001
        return JSONResponse(
            status_code=503,
            content=ReadyResponse(
                status="degraded", database="unreachable"
            ).model_dump(),
        )
    finally:
        if connection is not None:
            try:
                await connection.close()
            except Exception:  # noqa: BLE001
                connection = None
