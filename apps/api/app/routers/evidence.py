"""Read-only, tenant-scoped evidence endpoints.

Evidence is created by services and jobs, never by a request body from the
browser: there is deliberately no ``POST /evidence`` route here.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import NotFound
from app.models.evidence import Evidence, EvidenceSubjectType
from app.schemas.evidence import EvidenceItemOut, EvidenceOut
from app.services.evidence import build_chain

router = APIRouter(prefix="/evidence", tags=["evidence"])


@router.get("", response_model=list[EvidenceItemOut])
async def get_chain(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    subject_type: Annotated[EvidenceSubjectType, Query()],
    subject_id: Annotated[UUID, Query()],
) -> list[EvidenceItemOut]:
    """Return the ordered evidence chain for one subject.

    An unknown subject id is not an error: subject ids carry no foreign key,
    so this returns an empty list rather than a 404.
    """

    items = await build_chain(session, subject_type, subject_id)
    return [EvidenceItemOut.from_item(item) for item in items]


@router.get("/{evidence_id}", response_model=EvidenceOut)
async def get_evidence(
    evidence_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Evidence:
    """Return one tenant-visible evidence row."""

    evidence = await session.get(Evidence, evidence_id)
    if evidence is None:
        raise NotFound(f"Evidence {evidence_id} was not found")
    return evidence


__all__ = ["router"]
