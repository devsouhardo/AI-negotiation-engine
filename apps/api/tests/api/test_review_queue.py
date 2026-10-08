"""Review queue routing, typed resolution, and tenant isolation tests."""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.contract import Contract
from app.models.document import Document
from app.models.item import CanonicalItem, ItemPack
from app.models.job import Job
from app.models.review import ReviewItem
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.services.review import route_to_review
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"Review {label} {suffix}", f"review-{label}-{suffix}")
    db.add(tenant)
    await db.commit()
    return tenant


async def _review(  # noqa: PLR0913 -- helper mirrors the routing API contract
    db: AsyncSession,
    tenant: Tenant,
    *,
    kind: str = "other",
    subject_type: str = "item",
    subject_id: UUID | None = None,
    reason: str = "Needs a human decision",
    dedupe_key: str | None = None,
) -> ReviewItem:
    async with with_tenant(db, tenant.id):
        return await route_to_review(
            db,
            kind=kind,
            subject_type=subject_type,
            subject_id=subject_id or uuid4(),
            reason=reason,
            dedupe_key=dedupe_key,
        )


@pytest.mark.asyncio
async def test_route_dedupes_by_key(db: AsyncSession) -> None:
    tenant = await _tenant(db, "dedupe")
    subject_id = uuid4()
    first = await _review(db, tenant, subject_id=subject_id, reason="first")
    second = await _review(db, tenant, subject_id=subject_id, reason="updated")

    assert first.id == second.id
    assert second.reason == "updated"
    async with with_tenant(db, tenant.id):
        assert await db.scalar(select(ReviewItem).where(ReviewItem.dedupe_key == second.dedupe_key))


@pytest.mark.asyncio
async def test_list_filters_and_subject_summary(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "list")
    item = CanonicalItem.new(tenant_id=tenant.id, name="Nitrile gloves", base_unit="each")
    document = Document.new(
        tenant.id,
        id=uuid4(),
        storage_key="review/list.pdf",
        filename="quote.pdf",
        sha256=uuid4().hex,
        source="upload",
        kind="quote",
    )
    async with with_tenant(db, tenant.id):
        db.add_all([item, document])
        await db.flush()
    await _review(db, tenant, kind="item_match", subject_id=item.id)
    await _review(
        db,
        tenant,
        kind="sender_mismatch",
        subject_type="document",
        subject_id=document.id,
    )

    response = await client.get(
        "/review",
        params={"kind": "item_match", "subject_type": "item"},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["subject_summary"] == "Nitrile gloves"
    assert isinstance(body[0]["age_days"], int)


@pytest.mark.asyncio
async def test_admin_audience_items_are_hidden_from_buyers(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "audience")
    async with with_tenant(db, tenant.id):
        admin_only = await route_to_review(
            db,
            kind="contract_renewal",
            subject_type="contract",
            subject_id=uuid4(),
            reason="notice deadline missed",
            audience="admin",
        )
    await _review(db, tenant, reason="for everyone")

    async def reasons(role: str) -> set[str]:
        headers = auth_headers(tenant.id, role, org_id=tenant.auth_org_id)
        response = await client.get("/review", headers=headers)
        assert response.status_code == 200
        return {row["reason"] for row in response.json()}

    assert await reasons("admin") == {"notice deadline missed", "for everyone"}
    assert await reasons("buyer") == {"for everyone"}
    buyer = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    assert (await client.get(f"/review/{admin_only.id}", headers=buyer)).status_code == 404


@pytest.mark.asyncio
async def test_contract_alert_summary_and_notice_sent_with_date(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "contract")
    supplier = Supplier.new(
        tenant_id=tenant.id, name="Apex Packaging", normalized_name="apex packaging"
    )
    async with with_tenant(db, tenant.id):
        db.add(supplier)
        await db.flush()
        contract = Contract.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            effective_at=date(2025, 11, 5),
            expires_at=date(2026, 11, 5),
            reference="CON-11",
        )
        db.add(contract)
        await db.flush()
        renewal = await route_to_review(
            db,
            kind="contract_renewal",
            subject_type="contract",
            subject_id=contract.id,
            reason="notice deadline missed",
            audience="admin",
        )
    await db.commit()
    admin = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    listed = await client.get("/review", params={"kind": "contract_renewal"}, headers=admin)
    assert listed.status_code == 200
    assert listed.json()[0]["subject_summary"] == "CON-11 · Apex Packaging"

    resolved = await client.post(
        f"/review/{renewal.id}/resolve",
        json={"action": "notice_sent", "sent_on": "2026-10-01"},
        headers=admin,
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
    assert resolved.json()["resolution"] == {"action": "notice_sent", "sent_on": "2026-10-01"}


@pytest.mark.asyncio
async def test_resolve_confirm_pack_sets_confirmed_and_enqueues_normalize(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "pack")
    item = CanonicalItem.new(tenant_id=tenant.id, name="Pallets", base_unit="each")
    async with with_tenant(db, tenant.id):
        db.add(item)
        await db.flush()
        pack = ItemPack.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            pack_name="pallet",
        )
        db.add(pack)
        await db.flush()
    review = await _review(
        db,
        tenant,
        kind="pack_unresolved",
        subject_type="item_pack",
        subject_id=pack.id,
    )

    response = await client.post(
        f"/review/{review.id}/resolve",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"action": "confirm_pack", "units_per_pack": "48"},
    )

    assert response.status_code == 200
    async with with_tenant(db, tenant.id):
        await db.refresh(pack)
        assert pack.confirmed is True
        assert pack.units_per_pack == Decimal("48")
        job = await db.scalar(select(Job).where(Job.name == "normalize_observations"))
    assert job is not None


@pytest.mark.asyncio
async def test_resolve_wrong_action_for_kind_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "wrong-action")
    review = await _review(db, tenant, kind="sender_mismatch", subject_type="document")

    response = await client.post(
        f"/review/{review.id}/resolve",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"action": "confirm_pack", "units_per_pack": "48"},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "review_action_invalid"


@pytest.mark.asyncio
async def test_resolve_writes_audit_and_resolution(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "audit")
    review = await _review(db, tenant)

    response = await client.post(
        f"/review/{review.id}/resolve",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"action": "discard", "reason": "Not actionable"},
    )

    assert response.status_code == 200
    assert response.json()["resolution"] == {"action": "discard", "reason": "Not actionable"}
    async with with_tenant(db, tenant.id):
        audit = await db.scalar(
            select(AuditLog).where(
                AuditLog.action == "review.resolved", AuditLog.entity_id == review.id
            )
        )
    assert audit is not None


@pytest.mark.asyncio
async def test_dismiss_sets_status(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "dismiss")
    review = await _review(db, tenant)

    response = await client.post(
        f"/review/{review.id}/dismiss",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"reason": "Not actionable"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "dismissed"


@pytest.mark.asyncio
async def test_buyer_can_resolve_admin_can_resolve(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "roles")
    buyer_review = await _review(db, tenant, dedupe_key="buyer")
    admin_review = await _review(db, tenant, dedupe_key="admin")

    buyer = await client.post(
        f"/review/{buyer_review.id}/dismiss",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"reason": "Not actionable"},
    )
    admin = await client.post(
        f"/review/{admin_review.id}/dismiss",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"reason": "Not actionable"},
    )

    assert buyer.status_code == 200
    assert admin.status_code == 200


@pytest.mark.asyncio
async def test_cross_tenant_404(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant_a = await _tenant(db, "cross-a")
    tenant_b = await _tenant(db, "cross-b")
    review = await _review(db, tenant_a)

    response = await client.get(
        f"/review/{review.id}",
        headers=auth_headers(tenant_b.id, "buyer", org_id=tenant_b.auth_org_id),
    )

    assert response.status_code == 404


COVERS = [
    "GET /review",
    "GET /review/{item_id}",
    "POST /review/{item_id}/dismiss",
    "POST /review/{item_id}/resolve",
]
