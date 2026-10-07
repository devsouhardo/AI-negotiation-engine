"""API tests for permission dependencies and the permissions endpoint."""

from collections.abc import Callable, Iterator
from typing import Annotated

import httpx
import pytest
from app.auth.deps import require, require_role
from app.auth.permissions import Permission
from app.auth.principal import Principal
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.tenant import AppUser, Tenant
from app.services import denials
from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories import TenantIds


@pytest.fixture(autouse=True)
def _clear_denial_dedupe() -> Iterator[None]:
    denials._recent.clear()
    yield
    denials._recent.clear()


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


def _install_admin_route(app: FastAPI) -> None:
    router = APIRouter()

    @router.get("/test/admin-only")
    async def admin_only(
        _: Annotated[Principal, Depends(require_role("admin"))],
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


@pytest.mark.asyncio
async def test_denial_writes_auth_denied_audit_row(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    org_id = "org_permission_buyer_denied_audit"
    tenant = await _add_tenant(db, org_id)
    _install_policy_route(app, Permission.POLICY_WRITE)

    response = await client.get(
        "/test/policy",
        headers=auth_headers(TenantIds.first, "buyer", org_id=org_id),
    )

    assert response.status_code == 403
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "forbidden"
    assert response.json()["detail"] == "requires policy.write"

    async with with_tenant(db, tenant.id):
        buyer = await db.scalar(select(AppUser).where(AppUser.auth_user_id == "user_test"))
        assert buyer is not None
        rows = (await db.scalars(select(AuditLog).where(AuditLog.action == "auth.denied"))).all()

    assert len(rows) == 1
    row = rows[0]
    assert row.actor_type == "user"
    assert row.actor_id == buyer.id
    assert row.entity_type == "app_user"
    assert row.entity_id == buyer.id
    assert row.after == {
        "route": "GET /test/policy",
        "required_permission": "policy.write",
        "role": "buyer",
        "problem_type": "forbidden",
    }


@pytest.mark.asyncio
async def test_wrong_role_writes_auth_denied_audit_row(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    org_id = "org_role_buyer_denied_audit"
    tenant = await _add_tenant(db, org_id)
    _install_admin_route(app)

    response = await client.get(
        "/test/admin-only",
        headers=auth_headers(TenantIds.first, "buyer", org_id=org_id),
    )

    assert response.status_code == 403
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "forbidden"
    assert response.json()["detail"] == "requires role admin"

    async with with_tenant(db, tenant.id):
        buyer = await db.scalar(select(AppUser).where(AppUser.auth_user_id == "user_test"))
        assert buyer is not None
        rows = (await db.scalars(select(AuditLog).where(AuditLog.action == "auth.denied"))).all()

    assert len(rows) == 1
    row = rows[0]
    assert row.actor_type == "user"
    assert row.actor_id == buyer.id
    assert row.entity_type == "app_user"
    assert row.entity_id == buyer.id
    assert row.after == {
        "route": "GET /test/admin-only",
        "required_role": "admin",
        "role": "buyer",
        "problem_type": "forbidden",
    }


@pytest.mark.asyncio
async def test_repeated_identical_denials_in_one_minute_write_one_row(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current_time = 1000.0
    monkeypatch.setattr(denials, "_now", lambda: current_time)

    org_id = "org_permission_dedupe_audit"
    tenant = await _add_tenant(db, org_id)
    _install_policy_route(app, Permission.POLICY_WRITE)

    headers = auth_headers(TenantIds.first, "buyer", org_id=org_id)
    for _ in range(3):
        res = await client.get("/test/policy", headers=headers)
        assert res.status_code == 403

    async with with_tenant(db, tenant.id):
        rows = (await db.scalars(select(AuditLog).where(AuditLog.action == "auth.denied"))).all()
    assert len(rows) == 1

    current_time += 60.0
    res = await client.get("/test/policy", headers=headers)
    assert res.status_code == 403

    async with with_tenant(db, tenant.id):
        rows = (await db.scalars(select(AuditLog).where(AuditLog.action == "auth.denied"))).all()
    assert len(rows) == 2


@pytest.mark.asyncio
async def test_allowed_request_writes_no_auth_denied_row(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    org_id = "org_permission_allowed_audit"
    tenant = await _add_tenant(db, org_id)
    _install_policy_route(app, Permission.POLICY_WRITE)

    response = await client.get(
        "/test/policy",
        headers=auth_headers(TenantIds.first, "admin", org_id=org_id),
    )
    assert response.status_code == 200

    async with with_tenant(db, tenant.id):
        rows = (await db.scalars(select(AuditLog).where(AuditLog.action == "auth.denied"))).all()
    assert len(rows) == 0


COVERS = [
    "GET /me/permissions",
]
