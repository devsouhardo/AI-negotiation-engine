"""Authenticated hybrid retrieval endpoint."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import ValidationFailed
from app.models.document import DocumentKind
from app.services import retrieval
from app.services.retrieval import Hit

router = APIRouter(prefix="/search", tags=["search"])


@router.get("", response_model=list[Hit])
async def search_chunks(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    q: Annotated[str, Query(min_length=1)],
    k: Annotated[int, Query(ge=1, le=100)] = 8,
    supplier_id: Annotated[UUID | None, Query()] = None,
    kind: Annotated[DocumentKind | None, Query()] = None,
) -> list[Hit]:
    """Search the caller's non-quarantined document chunks."""

    if not q.strip():
        raise ValidationFailed("Search query must not be empty")
    return await retrieval.search(
        session,
        q,
        k,
        supplier_id=supplier_id,
        kind=kind,
    )


__all__ = ["router", "search_chunks"]
