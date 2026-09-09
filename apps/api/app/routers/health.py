from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.engine import get_engine
from app.schemas.health import HealthResponse, ReadyResponse

router = APIRouter(tags=["probes"], include_in_schema=False)


@router.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/readyz", response_model=ReadyResponse)
async def readyz(
    engine: Annotated[AsyncEngine, Depends(get_engine)],
) -> ReadyResponse | JSONResponse:
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return ReadyResponse(status="ok", database="ok")
    except Exception:
        return JSONResponse(
            status_code=503,
            content=ReadyResponse(status="degraded", database="unreachable").model_dump(),
        )
