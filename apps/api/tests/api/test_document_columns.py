"""Document column preview endpoint tests."""

import hashlib
import os
from collections.abc import Callable
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.integrations.storage import Storage, get_storage
from app.models.document import Document
from app.models.tenant import Tenant
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

FIXTURES = Path(__file__).parents[1] / "fixtures" / "tabular"


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Document columns {label} {suffix}",
        auth_org_id=f"document-columns-{label}-{suffix}",
        slug=f"document-columns-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


@pytest.fixture
def storage(app: FastAPI) -> Storage:
    client = Storage(
        endpoint=os.environ.get("STORAGE_ENDPOINT", "http://localhost:9000"),
        bucket=os.environ.get("STORAGE_BUCKET", "apron-test"),
        access_key=os.environ.get("STORAGE_ACCESS_KEY", "apron"),
        secret_key=os.environ.get("STORAGE_SECRET_KEY", "apronapron"),
    )
    app.dependency_overrides[get_storage] = lambda: client
    return client


async def _document(
    db: AsyncSession,
    storage: Storage,
    tenant: Tenant,
    *,
    fixture_name: str,
    mime: str,
) -> Document:
    data = (FIXTURES / fixture_name).read_bytes()
    key = f"t/{tenant.id}/doc/{uuid4()}/{fixture_name}"
    storage.put_bytes(key, data, mime)
    async with with_tenant(db, tenant.id):
        document = Document.new(
            tenant_id=tenant.id,
            storage_key=key,
            filename=fixture_name,
            mime=mime,
            size=len(data),
            sha256=hashlib.sha256(data + tenant.id.bytes).hexdigest(),
        )
        db.add(document)
        await db.flush()
    return document


@pytest.mark.asyncio
async def test_get_document_columns_returns_columns_three_sample_rows_and_the_row_count(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    tenant = await _tenant(db, "tabular")
    document = await _document(
        db,
        storage,
        tenant,
        fixture_name="netsuite_po_export.csv",
        mime="text/csv",
    )

    response = await client.get(
        f"/documents/{document.id}/columns",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["columns"] == [
        "PO Number",
        "Date",
        "Vendor",
        "Item",
        "Description",
        "Qty",
        "Rate",
        "Amount",
        "Currency",
        "Tax",
    ]
    assert len(body["sample"]) == 3
    assert body["sample"][0]["PO Number"] == "PO-1001"
    assert body["sample"][1]["Vendor"] == "Vendor 2"
    assert body["sample"][2]["Currency"] == "USD"
    # Every data row in the file, not just the sample, for "Start import · 23 rows".
    assert body["row_count"] == 23


@pytest.mark.asyncio
async def test_get_document_columns_rejects_non_tabular_media_type(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    tenant = await _tenant(db, "unsupported")
    document = await _document(
        db,
        storage,
        tenant,
        fixture_name="netsuite_po_export.csv",
        mime="application/pdf",
    )

    response = await client.get(
        f"/documents/{document.id}/columns",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 415
    assert response.json()["type"] == "unsupported_media_type"


@pytest.mark.asyncio
@pytest.mark.parametrize("document_id_source", ["unknown", "cross-tenant"])
async def test_get_document_columns_returns_not_found_for_invisible_document(
    document_id_source: str,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    tenant = await _tenant(db, f"not-found-{document_id_source}")
    other_tenant = await _tenant(db, f"other-{document_id_source}")
    document = await _document(
        db,
        storage,
        other_tenant,
        fixture_name="netsuite_po_export.csv",
        mime="text/csv",
    )
    document_id = document.id if document_id_source == "cross-tenant" else UUID(int=0)

    response = await client.get(
        f"/documents/{document_id}/columns",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


COVERS = [
    "GET /documents/{document_id}/columns",
]
