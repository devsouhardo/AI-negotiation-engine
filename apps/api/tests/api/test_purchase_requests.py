"""Purchase request API tests."""

from collections.abc import Callable
from datetime import date
from uuid import UUID

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.tenant import Tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories import TenantIds


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Purchase request {label}",
        slug=f"purchase-request-{label}",
        auth_org_id=f"org-purchase-request-{label}",
        ingest_key=f"purchase-request-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


def _request_payload() -> dict[str, object]:
    return {
        "needed_by": "2026-10-01",
        "notes": "Stockroom replenishment",
        "lines": [
            {
                "description": "Nitrile gloves",
                "quantity": "10",
                "unit": "box",
            }
        ],
    }


@pytest.mark.asyncio
async def test_create_sets_requester_and_draft(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create", TenantIds.first)
    response = await client.post(
        "/purchase-requests",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json=_request_payload(),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["requester_user_id"]
    assert body["status"] == "draft"
    assert body["needed_by"] == date(2026, 10, 1).isoformat()
    assert len(body["lines"]) == 1


@pytest.mark.asyncio
async def test_transition_draft_open_closed(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "transition", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    created = await client.post("/purchase-requests", headers=headers, json=_request_payload())
    request_id = created.json()["id"]

    opened = await client.patch(
        f"/purchase-requests/{request_id}", headers=headers, json={"status": "open"}
    )
    closed = await client.patch(
        f"/purchase-requests/{request_id}", headers=headers, json={"status": "closed"}
    )

    assert opened.status_code == 200
    assert opened.json()["status"] == "open"
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"

    async with with_tenant(db, tenant.id):
        audits = list(
            (
                await db.scalars(
                    select(AuditLog).where(
                        AuditLog.entity_id == UUID(request_id),
                        AuditLog.action == "purchase_request.status",
                    )
                )
            ).all()
        )
    assert len(audits) == 2


@pytest.mark.asyncio
async def test_illegal_transition_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "illegal", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    created = await client.post("/purchase-requests", headers=headers, json=_request_payload())
    request_id = created.json()["id"]
    await client.patch(f"/purchase-requests/{request_id}", headers=headers, json={"status": "open"})
    await client.patch(
        f"/purchase-requests/{request_id}", headers=headers, json={"status": "closed"}
    )

    response = await client.patch(
        f"/purchase-requests/{request_id}", headers=headers, json={"status": "open"}
    )

    assert response.status_code == 409
    assert response.json()["type"] == "invalid_transition"


@pytest.mark.asyncio
async def test_patch_rfq_sent_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "rfq", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    created = await client.post("/purchase-requests", headers=headers, json=_request_payload())

    response = await client.patch(
        f"/purchase-requests/{created.json()['id']}",
        headers=headers,
        json={"status": "rfq_sent"},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_line_quantity_zero_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "zero", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    payload = _request_payload()
    payload["lines"] = [{"description": "Gloves", "quantity": "0", "unit": "each"}]

    response = await client.post("/purchase-requests", headers=headers, json=payload)

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


COVERS = [
    "PATCH /purchase-requests/{request_id}",
    "POST /purchase-requests",
]
