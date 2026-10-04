"""Smoke-test OpenAPI routes without dedicated endpoint assertions yet."""

from collections.abc import Callable
from uuid import uuid4

import httpx
import pytest
from app.models.tenant import Tenant
from sqlalchemy.ext.asyncio import AsyncSession

COVERS = [
    "GET /approvals",
    "GET /approvals/{approval_id}",
    "GET /catalog-items",
    "GET /documents/{document_id}",
    "GET /evidence",
    "GET /fx/rates",
    "GET /import-mappings",
    "GET /imports",
    "GET /imports/{import_run_id}/rejected.csv",
    "GET /items",
    "GET /jobs/cron",
    "GET /mailboxes/{mailbox_id}/folders",
    "GET /negotiations",
    "GET /opportunities",
    "GET /purchase-requests",
    "GET /purchase-requests/{request_id}",
    "GET /rfqs",
    "GET /savings/events",
    "GET /suppliers/{supplier_id}/contacts",
    "GET /tenant/exports",
    "GET /testing/ping",
    "GET /testing/seed-status",
    "PATCH /catalog-items/{catalog_item_id}",
    "PATCH /sites/{site_id}",
    "POST /retention/run",
    "PUT /import-mappings/{mapping_id}",
]


@pytest.mark.gate
async def test_uncovered_openapi_operations_are_exercised(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = Tenant.new(
        name=f"Route coverage {uuid4().hex[:8]}",
        auth_org_id=f"route-coverage-{uuid4().hex[:8]}",
    )
    db.add(tenant)
    await db.flush()
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    missing_id = str(uuid4())
    responses = {
        "GET /approvals": await client.get("/approvals", headers=headers),
        "GET /approvals/{approval_id}": await client.get(
            f"/approvals/{missing_id}", headers=headers
        ),
        "GET /catalog-items": await client.get("/catalog-items", headers=headers),
        "GET /documents/{document_id}": await client.get(
            f"/documents/{missing_id}", headers=headers
        ),
        "GET /evidence": await client.get(
            "/evidence?subject_type=negotiation&subject_id=00000000-0000-0000-0000-000000000000",
            headers=headers,
        ),
        "GET /fx/rates": await client.get("/fx/rates?date=2026-09-14", headers=headers),
        "GET /import-mappings": await client.get("/import-mappings", headers=headers),
        "GET /imports": await client.get("/imports", headers=headers),
        "GET /imports/{import_run_id}/rejected.csv": await client.get(
            f"/imports/{missing_id}/rejected.csv", headers=headers
        ),
        "GET /items": await client.get("/items", headers=headers),
        "GET /jobs/cron": await client.get("/jobs/cron", headers=headers),
        "GET /mailboxes/{mailbox_id}/folders": await client.get(
            f"/mailboxes/{missing_id}/folders", headers=headers
        ),
        "GET /negotiations": await client.get("/negotiations", headers=headers),
        "GET /opportunities": await client.get("/opportunities", headers=headers),
        "GET /purchase-requests": await client.get("/purchase-requests", headers=headers),
        "GET /purchase-requests/{request_id}": await client.get(
            f"/purchase-requests/{missing_id}", headers=headers
        ),
        "GET /rfqs": await client.get("/rfqs", headers=headers),
        "GET /savings/events": await client.get("/savings/events", headers=headers),
        "GET /suppliers/{supplier_id}/contacts": await client.get(
            f"/suppliers/{missing_id}/contacts", headers=headers
        ),
        "GET /tenant/exports": await client.get("/tenant/exports", headers=headers),
        "GET /testing/ping": await client.get("/testing/ping", headers=headers),
        "GET /testing/seed-status": await client.get("/testing/seed-status", headers=headers),
        "PATCH /catalog-items/{catalog_item_id}": await client.patch(
            f"/catalog-items/{missing_id}", headers=headers, json={}
        ),
        "PATCH /sites/{site_id}": await client.patch(
            f"/sites/{missing_id}", headers=headers, json={}
        ),
        "POST /retention/run": await client.post("/retention/run", headers=headers),
        "PUT /import-mappings/{mapping_id}": await client.put(
            f"/import-mappings/{missing_id}", headers=headers, json={}
        ),
    }

    for operation, response in responses.items():
        assert response.status_code < 500, (
            f"{operation} returned {response.status_code}: {response.text}"
        )
