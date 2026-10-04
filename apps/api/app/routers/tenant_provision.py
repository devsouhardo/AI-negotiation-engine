"""Self-service provisioning of the API tenant for a new organization (#503)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import Claims
from app.auth.principal import verified_claims
from app.db.session import get_session
from app.schemas.tenant_provision import TenantProvisionRead, TenantProvisionRequest
from app.services.tenant_provision import provision_tenant

router = APIRouter(tags=["tenant-admin"])


@router.post(
    "/tenant/provision",
    response_model=TenantProvisionRead,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"model": TenantProvisionRead, "description": "Already provisioned"}},
)
async def provision(
    body: TenantProvisionRequest,
    response: Response,
    claims: Annotated[Claims, Depends(verified_claims)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TenantProvisionRead:
    """Create the tenant for the token's organization; only its owner may call this."""

    result = await provision_tenant(session, claims, body)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return result
