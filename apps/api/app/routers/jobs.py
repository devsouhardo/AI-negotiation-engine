"""Administrative job and cron observability endpoints."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require
from app.auth.permissions import Permission
from app.auth.principal import Principal
from app.db.session import get_session
from app.models.cron import Cron

router = APIRouter(tags=["jobs"])


class CronRead(BaseModel):
    """Public representation of a code-owned schedule."""

    model_config = ConfigDict(from_attributes=True)

    name: str
    schedule: str
    tenant_fanout: bool
    last_slot: datetime | None


@router.get("/jobs/cron", response_model=list[CronRead])
async def list_cron(
    _: Annotated[Principal, Depends(require(Permission.JOBS_ADMIN))],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[Cron]:
    """List registered schedules and their latest evaluated slots."""

    return list((await session.scalars(select(Cron).order_by(Cron.name))).all())


__all__ = ["router"]
