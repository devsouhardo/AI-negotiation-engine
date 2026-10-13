"""Contract and contract-constraint API tests."""

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import cast
from uuid import UUID

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.evidence import EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.opportunity import Opportunity
from app.models.tenant import Tenant
from app.services import evidence as evidence_service
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import create_probe_role, drop_probe_role, probe_url

COVERS = [
    "GET /contracts",
    "GET /contracts/{contract_id}",
    "POST /contracts",
    "POST /contracts/{contract_id}/constraints",
    "DELETE /contracts/{contract_id}/constraints/{constraint_id}",
]


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings) -> AsyncIterator[None]:
    """Use an ordinary role for the endpoint's cross-tenant isolation proof."""

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for contract RLS tests")
    await create_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))
    try:
        yield
    finally:
        await drop_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))


@pytest.fixture
async def probe_engine(settings: Settings, _probe_role: None) -> AsyncIterator[AsyncEngine]:
    """Connect as NOSUPERUSER/NOBYPASSRLS for the isolation proof."""

    del _probe_role
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for contract RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID = TenantIds.first) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Contract {label}",
        slug=f"contract-{label}",
        auth_org_id=f"org-contract-{label}",
        ingest_key=f"contract-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


async def _supplier(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    name: str = "Apex Packaging Co",
    *,
    do_not_cite: bool | None = None,
) -> dict[str, object]:
    body: dict[str, object] = {"name": name}
    if do_not_cite is not None:
        body["do_not_cite"] = do_not_cite
    response = await client.post("/suppliers", headers=headers, json=body)
    assert response.status_code == 201
    return cast("dict[str, object]", response.json())


def _constraints() -> list[dict[str, object]]:
    return [
        {
            "kind": "pricing",
            "value": {"basis": "fixed_list"},
            "clause_text": "Prices are based on the fixed list.",
            "page": 1,
        },
        {
            "kind": "min_volume",
            "value": {"amount": "300000", "currency": "USD", "period": "year"},
            "clause_text": "Annual minimum volume is USD 300,000.",
            "clause_ref": "2.1",
            "page": 2,
        },
        {
            "kind": "payment_terms",
            "value": {"net_days": 45, "discount_pct": None, "discount_days": None},
            "clause_text": "Payment is due Net 45.",
            "page": 2,
        },
        {
            "kind": "renewal",
            "value": {"auto": True, "term_months": 12, "notice_days": 60},
            "clause_text": "The agreement renews for twelve months unless notice is given.",
            "page": 3,
        },
        {
            "kind": "termination",
            "value": {"notice_days": 90, "for_convenience": True},
            "clause_text": "Either party may terminate for convenience on 90 days notice.",
            "page": 3,
        },
        {
            "kind": "exclusivity",
            "value": {"exclusive": False},
            "clause_text": "This agreement is non-exclusive.",
            "page": 3,
        },
        {
            "kind": "price_adjustment",
            "value": {"index": "CPI", "cap_pct": "0.03"},
            "clause_text": "Annual adjustments are capped at 3 percent CPI-linked.",
            "page": 4,
        },
        {
            "kind": "confidentiality",
            "value": {"pricing_confidential": True},
            "clause_text": "Pricing information is confidential.",
            "page": 5,
        },
        {
            "kind": "payment_terms",
            "value": {"net_days": 45, "discount_pct": "0", "discount_days": 0},
            "clause_text": "Invoices are payable under the payment schedule.",
            "page": 5,
        },
    ]


@pytest.mark.asyncio
async def test_create_con11_with_nine_constraints(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "create")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)
    response = await client.post(
        "/contracts",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "reference": "CON-11",
            "effective_at": "2025-10-01",
            "expires_at": "2026-09-30",
            "constraints": _constraints(),
        },
    )

    assert response.status_code == 201
    contract = response.json()
    assert contract["reference"] == "CON-11"
    assert len(contract["constraints"]) == 9
    supplier_response = await client.get(f"/suppliers/{supplier['id']}", headers=headers)
    assert supplier_response.json()["do_not_cite"] is True


@pytest.mark.asyncio
async def test_contract_carries_supplier_name_and_label(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Screens name a contract and its supplier, never an id prefix (#621)."""
    tenant = await _tenant(db, "label")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Apex Packaging Co")
    referenced = await client.post(
        "/contracts",
        headers=headers,
        json={"supplier_id": supplier["id"], "reference": "CON-11", "effective_at": "2025-10-01"},
    )
    unreferenced = await client.post(
        "/contracts",
        headers=headers,
        json={"supplier_id": supplier["id"], "effective_at": "2026-10-06"},
    )

    assert referenced.json()["label"] == "CON-11"
    assert referenced.json()["supplier_name"] == "Apex Packaging Co"
    assert unreferenced.json()["label"] == "Contract with Apex Packaging Co, effective 2026-10-06"
    listed = await client.get("/contracts", headers=headers)
    assert {row["supplier_name"] for row in listed.json()["items"]} == {"Apex Packaging Co"}


@pytest.mark.asyncio
async def test_contract_says_when_notice_was_due_and_names_what_uses_a_term(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """The notice due date, the expiring-soon flag, and an opportunity named by its item (#798)."""

    tenant = await _tenant(db, "uses")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers)
    today = datetime.now(UTC).date()
    expires = today + timedelta(days=29)
    created = (
        await client.post(
            "/contracts",
            headers=headers,
            json={
                "supplier_id": supplier["id"],
                "reference": "CON-11",
                "effective_at": (today - timedelta(days=300)).isoformat(),
                "expires_at": expires.isoformat(),
                "constraints": _constraints(),
            },
        )
    ).json()
    adjustment = next(c for c in created["constraints"] if c["kind"] == "price_adjustment")
    async with with_tenant(db, tenant.id):
        item = CanonicalItem.new(
            tenant_id=tenant.id, name="Nitrile gloves, medium", base_unit="each"
        )
        db.add(item)
        await db.flush()
        opportunity = Opportunity.new(
            tenant_id=tenant.id,
            kind="contract_breach",
            supplier_id=UUID(cast("str", supplier["id"])),
            alternative_type="contract",
            alternative_id=UUID(created["id"]),
            confidence="verified",
            currency="USD",
            annual_volume=Decimal(1000),
            dedupe_key="breach:gloves",
            last_scanned_at=datetime.now(UTC),
            canonical_item_id=item.id,
        )
        db.add(opportunity)
        await db.flush()
        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.CONTRACT_CONSTRAINT,
            source_id=UUID(adjustment["id"]),
            quoted_text=adjustment["clause_text"],
        )
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.OPPORTUNITY,
            subject_id=opportunity.id,
            evidence_id=evidence.id,
            role=EvidenceRole.CONTRACT,
        )
        await db.flush()

    body = (await client.get(f"/contracts/{created['id']}", headers=headers)).json()

    assert body["renewal_notice_due"] == (expires - timedelta(days=60)).isoformat()
    assert (body["renewal_notice_missed"], body["expiring_soon"]) == (True, True)
    uses = next(c for c in body["constraints"] if c["kind"] == "price_adjustment")["used_by"]
    assert [(use["type"], use["label"]) for use in uses] == [
        ("opportunity", "Nitrile gloves, medium"),
        ("rule", "Contract breach detector"),
    ]


@pytest.mark.asyncio
async def test_confidentiality_sets_do_not_cite_and_audits(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "confidentiality")
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Confidential Supplier", do_not_cite=False)
    contract_response = await client.post(
        "/contracts",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "effective_at": "2026-01-01",
        },
    )
    contract_id = contract_response.json()["id"]
    constraint_response = await client.post(
        f"/contracts/{contract_id}/constraints",
        headers=headers,
        json={
            "kind": "confidentiality",
            "value": {"pricing_confidential": True},
            "clause_text": "Pricing is confidential.",
            "page": 1,
        },
    )

    assert constraint_response.status_code == 201
    supplier_response = await client.get(f"/suppliers/{supplier['id']}", headers=headers)
    assert supplier_response.json()["do_not_cite"] is True
    supplier_id = UUID(cast("str", supplier["id"]))
    async with with_tenant(db, tenant.id):
        rows = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.entity_id == supplier_id,
                    AuditLog.action == "supplier.do_not_cite",
                )
            )
        ).all()
        constraint_rows = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "contract_constraint.create",
                    AuditLog.entity_id == UUID(constraint_response.json()["id"]),
                )
            )
        ).all()
    assert len(rows) == 1
    assert rows[0].before is not None and rows[0].before["do_not_cite"] is False
    assert rows[0].after is not None and rows[0].after["do_not_cite"] is True
    assert len(constraint_rows) == 1


@pytest.mark.asyncio
async def test_confidentiality_false_value_does_not_flip(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "false")
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Non Confidential Supplier", do_not_cite=False)
    contract = await client.post(
        "/contracts",
        headers=headers,
        json={"supplier_id": supplier["id"], "effective_at": "2026-01-01"},
    )
    response = await client.post(
        f"/contracts/{contract.json()['id']}/constraints",
        headers=headers,
        json={
            "kind": "confidentiality",
            "value": {"pricing_confidential": False},
            "clause_text": "Pricing may be disclosed.",
        },
    )

    assert response.status_code == 201
    supplier_response = await client.get(f"/suppliers/{supplier['id']}", headers=headers)
    assert supplier_response.json()["do_not_cite"] is False


@pytest.mark.asyncio
async def test_delete_confidentiality_keeps_flag(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "delete")
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Delete Confidential Supplier", do_not_cite=False)
    contract = await client.post(
        "/contracts",
        headers=headers,
        json={"supplier_id": supplier["id"], "effective_at": "2026-01-01"},
    )
    constraint = await client.post(
        f"/contracts/{contract.json()['id']}/constraints",
        headers=headers,
        json={
            "kind": "confidentiality",
            "value": {"pricing_confidential": True},
            "clause_text": "Pricing is confidential.",
        },
    )
    assert constraint.status_code == 201
    deleted = await client.delete(
        f"/contracts/{contract.json()['id']}/constraints/{constraint.json()['id']}",
        headers=headers,
    )

    assert deleted.status_code == 204
    supplier_response = await client.get(f"/suppliers/{supplier['id']}", headers=headers)
    assert supplier_response.json()["do_not_cite"] is True


@pytest.mark.asyncio
async def test_expires_before_effective_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "dates")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Date Supplier")
    response = await client.post(
        "/contracts",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "effective_at": "2026-01-02",
            "expires_at": "2026-01-01",
        },
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_duplicate_reference_same_supplier_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "duplicate")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Duplicate Contract Supplier")
    payload = {
        "supplier_id": supplier["id"],
        "reference": "CON-DUP",
        "effective_at": "2026-01-01",
    }
    first = await client.post("/contracts", headers=headers, json=payload)
    second = await client.post("/contracts", headers=headers, json=payload)

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["type"] == "contract_exists"


@pytest.mark.asyncio
async def test_list_active_filter(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "active")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Active Contract Supplier")
    await client.post(
        "/contracts",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "reference": "CON-EXPIRED",
            "effective_at": "2025-01-01",
            "expires_at": "2025-12-31",
        },
    )
    active = await client.post(
        "/contracts",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "reference": "CON-ACTIVE",
            "effective_at": "2025-01-01",
            "expires_at": "2027-12-31",
        },
    )
    assert active.status_code == 201
    response = await client.get("/contracts?active=true", headers=headers)

    assert response.status_code == 200
    assert [item["reference"] for item in response.json()["items"]] == ["CON-ACTIVE"]


@pytest.mark.asyncio
async def test_unknown_kind_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "unknown")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    supplier = await _supplier(client, headers, "Unknown Kind Supplier")
    response = await client.post(
        "/contracts",
        headers=headers,
        json={
            "supplier_id": supplier["id"],
            "effective_at": "2026-01-01",
            "constraints": [
                {
                    "kind": "unknown",
                    "value": {},
                    "clause_text": "Unknown.",
                }
            ],
        },
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_cross_tenant_404(
    client: httpx.AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant_a = Tenant.new(
        "Contract Cross A",
        "org-contract-cross-a",
        slug="contract-cross-a",
    )
    tenant_b = Tenant.new(
        "Contract Cross B",
        "org-contract-cross-b",
        slug="contract-cross-b",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add_all((tenant_a, tenant_b))
        await admin.commit()

    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = app.dependency_overrides[get_session]
        app.dependency_overrides[get_session] = lambda: probe
        try:
            headers_a = auth_headers(tenant_a.id, "admin", org_id=tenant_a.auth_org_id)
            headers_b = auth_headers(tenant_b.id, "admin", org_id=tenant_b.auth_org_id)
            supplier = await _supplier(client, headers_a, "Cross Tenant Contract Supplier")
            created = await client.post(
                "/contracts",
                headers=headers_a,
                json={"supplier_id": supplier["id"], "effective_at": "2026-01-01"},
            )
            response = await client.get(f"/contracts/{created.json()['id']}", headers=headers_b)
        finally:
            app.dependency_overrides[get_session] = original_override

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"
