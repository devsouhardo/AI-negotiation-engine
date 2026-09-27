"""API tests for permission dependencies and the permissions endpoint."""

from collections.abc import Callable
from typing import Annotated

import httpx
import pytest
from app.auth.deps import require
from app.auth.permissions import Permission
from app.auth.principal import Principal
from app.models.tenant import Tenant
from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories import TenantIds


async def _add_tenant(db: AsyncSession, auth_org_id: str) -> Tenant:
    tenant = Tenant.new(name="Test Tenant", auth_org_id=auth_org_id)
    db.add(tenant)
    await db.flush()
    return tenant


def _install_policy_route(app: FastAPI, permission: Permission) -> None:
    router = APIRouter()

    @router.get("/test/policy")
    async def policy(
        _: Annotated[Principal, Depends(require(permission))],
    ) -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(router)


@pytest.mark.asyncio
async def test_buyer_gets_403_problem_details_with_permission_name(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    org_id = "org_permission_buyer_denied"
    await _add_tenant(db, org_id)
    _install_policy_route(app, Permission.POLICY_WRITE)

    response = await client.get(
        "/test/policy",
        headers=auth_headers(TenantIds.first, "buyer", org_id=org_id),
    )

    assert response.status_code == 403
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "forbidden"
    assert response.json()["detail"] == "requires policy.write"


@pytest.mark.asyncio
async def test_admin_passes(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    org_id = "org_permission_admin_allowed"
    await _add_tenant(db, org_id)
    _install_policy_route(app, Permission.POLICY_WRITE)

    response = await client.get(
        "/test/policy",
        headers=auth_headers(TenantIds.first, "admin", org_id=org_id),
    )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_me_permissions_lists_role_permissions(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    org_id = "org_permission_list"
    await _add_tenant(db, org_id)

    response = await client.get(
        "/me/permissions",
        headers=auth_headers(TenantIds.first, "buyer", org_id=org_id),
    )

    assert response.status_code == 200
    assert response.json() == {
        "permissions": [
            "approval.decide.medium",
            "document.write",
            "negotiation.write",
            "opportunity.dismiss",
            "review.resolve",
        ]
    }


COVERS = [
    "GET /me/permissions",
]
