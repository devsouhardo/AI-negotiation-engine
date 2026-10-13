"""Review queue routing, typed resolution, and tenant isolation tests."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.contract import Contract
from app.models.document import Document
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.job import Job
from app.models.opportunity import Opportunity
from app.models.price_observation import PriceObservation, SourceType
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewItem
from app.models.savings import SavingsEvent, SavingsStage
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


async def _supplier(db: AsyncSession, tenant: Tenant, name: str) -> Supplier:
    supplier = Supplier.new(tenant_id=tenant.id, name=name, normalized_name=name.lower())
    async with with_tenant(db, tenant.id):
        db.add(supplier)
        await db.flush()
    return supplier


async def _names(
    client: httpx.AsyncClient,
    tenant: Tenant,
    review: ReviewItem,
    auth_headers: Callable[..., dict[str, str]],
) -> dict[str, object]:
    response = await client.get(
        f"/review/{review.id}", headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    )
    assert response.status_code == 200
    names: dict[str, object] = response.json()["names"]
    return names


@pytest.mark.asyncio
async def test_sender_mismatch_names_the_claimed_supplier_and_sender(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "names-sender")
    apex = await _supplier(db, tenant, "Apex Packaging Co")
    email = Document.new(
        tenant.id,
        id=uuid4(),
        storage_key="review/spoof.eml",
        filename="spoof.eml",
        sha256=uuid4().hex,
        source="email",
        kind="email",
        meta={
            "original_from": {
                "display_name": "Apex Packaging",
                "address": "billing@apex-pack-billing.example",
            }
        },
    )
    async with with_tenant(db, tenant.id):
        db.add(email)
        await db.flush()
        review = await route_to_review(
            db,
            kind="sender_mismatch",
            subject_type="document",
            subject_id=email.id,
            reason="unauthenticated_headers, display_name_claims_known_supplier",
            payload={"claimed_supplier_id": str(apex.id)},
        )

    names = await _names(client, tenant, review, auth_headers)

    assert names["supplier_name"] == "Apex Packaging Co"
    assert names["sender_address"] == "billing@apex-pack-billing.example"


@pytest.mark.asyncio
async def test_savings_questions_name_their_supplier_and_item(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "names-savings")
    bluepeak = await _supplier(db, tenant, "Bluepeak Industrial")
    item = CanonicalItem.new(tenant_id=tenant.id, name="Stretch film", base_unit="roll")
    async with with_tenant(db, tenant.id):
        db.add(item)
        await db.flush()
        baseline = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=bluepeak.id,
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=datetime(2026, 6, 1, tzinfo=UTC),
            quoted_price=Decimal("4.85"),
            quoted_unit="roll",
            currency="USD",
        )
        db.add(baseline)
        await db.flush()
        event = SavingsEvent.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=bluepeak.id,
            baseline_price=Decimal("4.85"),
            baseline_source=SourceType.INVOICE.value,
            baseline_observation_id=baseline.id,
            baseline_date=date(2026, 6, 1),
            quantity=Decimal("1000"),
            currency="USD",
            agreed_price=Decimal("4.68"),
            status=SavingsStage.AGREED,
        )
        opportunity = Opportunity.new(
            tenant_id=tenant.id,
            kind="cheaper_quote",
            supplier_id=bluepeak.id,
            canonical_item_id=item.id,
            alternative_type="quote_line",
            alternative_id=uuid4(),
            confidence="unverified",
            currency="USD",
            annual_volume=Decimal("1000"),
            dedupe_key=f"names-{uuid4().hex}",
            last_scanned_at=datetime.now(UTC),
        )
        db.add_all([event, opportunity])
        await db.flush()
    honoured = await _review(
        db,
        tenant,
        subject_type="savings_event",
        subject_id=event.id,
        reason="agreed_price_not_honoured: agreed 4.680 observed 4.850",
    )
    moved = await _review(
        db, tenant, kind="baseline_changed", subject_type="opportunity", subject_id=opportunity.id
    )

    for review in (honoured, moved):
        names = await _names(client, tenant, review, auth_headers)
        assert names["supplier_name"] == "Bluepeak Industrial"
        assert names["item_name"] == "Stretch film"


@pytest.mark.asyncio
async def test_pack_questions_name_the_pack_its_proposed_units_and_the_quote_text(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "names-pack")
    crestline = await _supplier(db, tenant, "Crestline Distribution")
    item = CanonicalItem.new(tenant_id=tenant.id, name="Nitrile gloves, medium", base_unit="each")
    async with with_tenant(db, tenant.id):
        db.add(item)
        await db.flush()
        pack = ItemPack.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            pack_name="case",
            units_per_pack=Decimal("1000"),
        )
        packless = CatalogItem.new(
            tenant_id=tenant.id,
            supplier_id=crestline.id,
            supplier_sku=None,
            description="Gloves nitrile M, carton",
            canonical_item_id=item.id,
        )
        quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=crestline.id,
            quoted_at=date(2026, 9, 5),
            currency="USD",
            reference="SQ-2031-C",
        )
        db.add_all([pack, packless, quote])
        await db.flush()
        line = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=quote.id,
            line_no=1,
            supplier_description="Nitrile gloves, medium",
            quoted_price=Decimal("470"),
            quoted_unit="case",
            currency="USD",
            canonical_item_id=item.id,
            pack_name="case",
            pack_qty_claimed=Decimal("10"),
            item_pack_id=pack.id,
        )
        line.evidence_span = "Nitrile gloves medium, case of 10 boxes x 100, 470.00 USD"
        db.add(line)
        await db.flush()
    on_pack = await _review(
        db, tenant, kind="pack_unresolved", subject_type="item_pack", subject_id=pack.id
    )
    on_line = await _review(
        db, tenant, kind="pack_unresolved", subject_type="catalog_item", subject_id=packless.id
    )

    pack_names = await _names(client, tenant, on_pack, auth_headers)
    assert Decimal(str(pack_names.pop("proposed_units"))) == Decimal("1000")
    assert pack_names == {
        "supplier_name": "Crestline Distribution",
        "item_name": "Nitrile gloves, medium",
        "base_unit": "each",
        "sender_address": None,
        "pack_name": "case",
        "quote_text": "Nitrile gloves medium, case of 10 boxes x 100, 470.00 USD",
        "quote_reference": "SQ-2031-C",
    }
    supplier_line = await _names(client, tenant, on_line, auth_headers)
    assert supplier_line["supplier_name"] == "Crestline Distribution"
    assert supplier_line["item_name"] == "Nitrile gloves, medium"
    assert supplier_line["base_unit"] == "each"
    assert supplier_line["quote_text"] == "Gloves nitrile M, carton"
    assert supplier_line["proposed_units"] is None


@pytest.mark.asyncio
async def test_other_questions_carry_empty_names(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "names-none")
    review = await _review(db, tenant)

    names = await _names(client, tenant, review, auth_headers)

    assert set(names.values()) == {None}


@pytest.mark.asyncio
async def test_supplier_filter_lists_that_suppliers_questions_and_the_profile_counts_them(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "by-supplier")
    apex = await _supplier(db, tenant, "Apex Packaging Co")
    bluepeak = await _supplier(db, tenant, "Bluepeak Industrial")
    line = CatalogItem.new(
        tenant_id=tenant.id, supplier_id=apex.id, supplier_sku=None, description="Tape 48mm"
    )
    contract = Contract.new(
        tenant_id=tenant.id,
        supplier_id=bluepeak.id,
        effective_at=date(2025, 11, 5),
        expires_at=date(2026, 11, 5),
        reference="CON-12",
    )
    spoof = Document.new(
        tenant.id,
        id=uuid4(),
        storage_key="review/claims-apex.eml",
        filename="claims-apex.eml",
        sha256=uuid4().hex,
        source="email",
        kind="email",
    )
    async with with_tenant(db, tenant.id):
        db.add_all([line, contract, spoof])
        await db.flush()
        claims_apex = await route_to_review(
            db,
            kind="sender_mismatch",
            subject_type="document",
            subject_id=spoof.id,
            reason="display_name_claims_known_supplier",
            payload={"claimed_supplier_id": str(apex.id)},
        )
    match = await _review(
        db, tenant, kind="item_match", subject_type="catalog_item", subject_id=line.id
    )
    await _review(
        db, tenant, kind="contract_expiry", subject_type="contract", subject_id=contract.id
    )
    await _review(db, tenant)
    buyer = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    listed = await client.get("/review", params={"supplier_id": str(apex.id)}, headers=buyer)

    assert listed.status_code == 200
    assert {row["id"] for row in listed.json()} == {str(match.id), str(claims_apex.id)}
    assert {row["names"]["supplier_name"] for row in listed.json()} == {"Apex Packaging Co"}
    profile = await client.get(f"/suppliers/{apex.id}/profile", headers=buyer)
    assert profile.status_code == 200
    assert profile.json()["open_review_items"] == 2


@pytest.mark.asyncio
async def test_a_dismissed_item_match_is_asked_again_while_its_line_is_unmatched(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "reopen")
    apex = await _supplier(db, tenant, "Apex Packaging Co")
    line = CatalogItem.new(
        tenant_id=tenant.id, supplier_id=apex.id, supplier_sku=None, description="Tape 48mm"
    )
    async with with_tenant(db, tenant.id):
        db.add(line)
        await db.flush()
    # Ids, not rows: a request expires the rows this session loaded.
    match = (
        await _review(
            db, tenant, kind="item_match", subject_type="catalog_item", subject_id=line.id
        )
    ).id
    other = (await _review(db, tenant)).id
    buyer = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    async def reopen(review_id: UUID) -> httpx.Response:
        return await client.post(f"/review/{review_id}/reopen", headers=buyer)

    async def dismiss(review_id: UUID) -> None:
        response = await client.post(
            f"/review/{review_id}/dismiss", headers=buyer, json={"reason": "Not now"}
        )
        assert response.status_code == 200

    assert (await reopen(match)).json()["type"] == "review_not_reopenable"
    await dismiss(match)
    await dismiss(other)

    reopened = await reopen(match)

    assert reopened.status_code == 200
    body = reopened.json()
    assert (body["status"], body["resolution"], body["resolved_by"]) == ("open", None, None)
    async with with_tenant(db, tenant.id):
        audit = await db.scalar(
            select(AuditLog).where(
                AuditLog.action == "review.reopened", AuditLog.entity_id == match
            )
        )
    assert audit is not None
    assert (await reopen(other)).json()["type"] == "review_not_reopenable"

    # Matched since it was dismissed: nothing is left to ask.
    await dismiss(match)
    item = CanonicalItem.new(tenant_id=tenant.id, name="Packing tape", base_unit="roll")
    async with with_tenant(db, tenant.id):
        db.add(item)
        await db.flush()
        stored = await db.get(CatalogItem, line.id)
        assert stored is not None
        stored.canonical_item_id = item.id
        await db.flush()
    matched = await reopen(match)
    assert matched.status_code == 409
    assert matched.json()["type"] == "review_subject_matched"


COVERS = [
    "GET /review",
    "GET /review/{item_id}",
    "POST /review/{item_id}/dismiss",
    "POST /review/{item_id}/reopen",
    "POST /review/{item_id}/resolve",
]
