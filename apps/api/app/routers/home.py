"""Home's read models (#774)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.schemas.home import DealOut
from app.services.deals import deals_in_motion

router = APIRouter(prefix="/home", tags=["home"])


@router.get("/deals", response_model=list[DealOut])
async def list_deals(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> list[DealOut]:
    """Each item and supplier pair in motion, most urgent first, with the action that moves it."""

    return await deals_in_motion(session, principal)


__all__ = ["router"]
