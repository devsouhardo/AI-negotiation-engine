"""The quote comparison screen: per RFQ or per canonical item."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import ValidationFailed
from app.schemas.compare import Comparison
from app.services.comparison import compare

router = APIRouter(tags=["compare"])


@router.get("/compare", response_model=Comparison)
async def get_comparison(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    rfq_id: Annotated[UUID | None, Query()] = None,
    canonical_item_id: Annotated[UUID | None, Query()] = None,
) -> Comparison:
    """Compare quotes against the baseline for one RFQ or one canonical item."""

    if rfq_id is None and canonical_item_id is None:
        raise ValidationFailed("either rfq_id or canonical_item_id is required")
    return await compare(session, rfq_id=rfq_id, canonical_item_id=canonical_item_id)


__all__ = ["router"]
