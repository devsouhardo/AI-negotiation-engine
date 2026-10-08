"""Opportunity model, scan job and API tests (issue #241)."""

from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.engine import _async_database_url
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.evidence import Evidence, EvidenceLink
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem
from app.models.negotiation_policy import NegotiationPolicy
from app.models.opportunity import Opportunity
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewItem
from app.models.savings import SavingsEvent
from app.models.supplier import Supplier, SupplierContact
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.rules.savings import identified as identified_savings_of
from app.seed.harbor_fresh import _reset_seeded, seed_tenant
from app.services import opportunities as opportunities_service
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool


def _headers(tenant: Tenant, auth_headers: Callable[..., dict[str, str]]) -> dict[str, str]:
    return auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)


async def _fixture(
    db: AsyncSession, label: str
) -> tuple[Tenant, Supplier, Supplier, CanonicalItem, PriceObservation, QuoteLine]:
    """A tenant with one baseline-eligible item and one cheaper alternative quote."""

    tenant = Tenant.new(f"Opportunity {label}", f"opp-{label}-{uuid4().hex[:10]}")
    db.add(tenant)
    await db.commit()

    async with with_tenant(db, tenant.id):
        baseline_supplier = Supplier.new(
            tenant_id=tenant.id, name="Baseline Supply Co", normalized_name="baseline supply co"
        )
        alt_supplier = Supplier.new(
            tenant_id=tenant.id, name="Cheaper Supply Co", normalized_name="cheaper supply co"
        )
        db.add_all([baseline_supplier, alt_supplier])
        await db.flush()

        item = CanonicalItem.new(tenant_id=tenant.id, name="Test widget", base_unit="each")
        db.add(item)
        await db.flush()

        invoice = Invoice.new(
            tenant_id=tenant.id,
            supplier_id=baseline_supplier.id,
            invoice_number=f"INV-{label}",
            issued_at=date(2026, 6, 1),
            currency="USD",
        )
        invoice.paid_at = date(2026, 6, 10)
        db.add(invoice)
        await db.flush()
        invoice_line = InvoiceLine.new(
            tenant_id=tenant.id,
            invoice_id=invoice.id,
            line_no=1,
            description="Widget",
            quantity=Decimal("1000"),
            unit="each",
            unit_price=Decimal("10.00"),
        )
        db.add(invoice_line)
        await db.flush()

        baseline_observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=baseline_supplier.id,
            source_type=SourceType.INVOICE,
            source_id=invoice_line.id,
            observed_at=datetime(2026, 6, 1, tzinfo=UTC),
            quoted_price=Decimal("10.00"),
            quoted_unit="each",
            quantity=Decimal("1000"),
            currency="USD",
        )
        baseline_observation.normalized_unit_price = Decimal("10.00")
        baseline_observation.normalization_status = NormalizationStatus.NORMALIZED.value
        db.add(baseline_observation)
        await db.flush()

        supplier_quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=alt_supplier.id,
            quoted_at=date(2026, 6, 1),
            currency="USD",
        )
        db.add(supplier_quote)
        await db.flush()
        quote_line = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=supplier_quote.id,
            line_no=1,
            supplier_description="Widget, cheaper",
            canonical_item_id=item.id,
            quoted_price=Decimal("9.00"),
            quoted_unit="each",
            currency="USD",
        )
        quote_line.normalized_unit_price = Decimal("9.00")
        quote_line.normalization_status = "normalized"
        db.add(quote_line)
        await db.flush()

    return tenant, baseline_supplier, alt_supplier, item, baseline_observation, quote_line


def _detected(  # noqa: PLR0913 -- test helper mirrors the Detected constructor
    item: CanonicalItem,
    alt_supplier: Supplier,
    baseline_observation: PriceObservation,
    quote_line: QuoteLine,
    *,
    savings: Decimal = Decimal("1000.00"),
    confidence: str = "verified",
    assumptions: tuple[str, ...] = (),
    constraint_id: UUID | None = None,
) -> opportunities_service.Detected:
    return opportunities_service.Detected(
        kind="cheaper_quote",
        canonical_item_id=item.id,
        supplier_id=alt_supplier.id,
        baseline_observation_id=baseline_observation.id,
        alternative_type="quote_line",
        alternative_id=quote_line.id,
        identified_savings=savings,
        currency="USD",
        annual_volume=Decimal("1000"),
        confidence=confidence,
        calc_text="(10.00 - 9.00) x 1,000 = 1,000.00 USD/yr",
        assumptions=assumptions,
        constraint_id=constraint_id,
    )


@pytest.mark.asyncio
async def test_unverified_row_has_null_savings_even_if_db_value_set() -> None:
    """The API schema nulls out identified_savings for unverified rows, always."""

    from app.schemas.opportunity import OpportunityOut  # noqa: PLC0415

    data = {
        "id": uuid4(),
        "kind": "cheaper_quote",
        "status": "open",
        "confidence": "unverified",
        "title": "Switch Widget to Cheaper Co",
        "supplier": {"id": uuid4(), "name": "Cheaper Co"},
        "item": {"id": uuid4(), "name": "Widget"},
        "identified_savings": Decimal("999.99"),
        "currency": "USD",
        "annual_volume": Decimal("1000"),
        "can_negotiate": False,
        "negotiate_block_reason": "Supplier score is unavailable.",
        "dismiss_reason": None,
        "last_scanned_at": datetime.now(UTC),
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    }

    out = OpportunityOut.model_validate(data)

    assert out.identified_savings is None
    assert out.can_negotiate is False
    assert out.negotiate_block_reason == "Supplier score is unavailable."


@pytest.mark.asyncio
async def test_db_check_rejects_savings_on_unverified(db: AsyncSession) -> None:
    tenant, _, alt_supplier, item, baseline_observation, quote_line = await _fixture(db, "check")

    with pytest.raises(IntegrityError):
        async with with_tenant(db, tenant.id):
            bad = Opportunity.new(
                tenant_id=tenant.id,
                kind="cheaper_quote",
                supplier_id=alt_supplier.id,
                canonical_item_id=item.id,
                baseline_observation_id=baseline_observation.id,
                alternative_type="quote_line",
                alternative_id=quote_line.id,
                confidence="unverified",
                identified_savings=Decimal("5.00"),
                currency="USD",
                annual_volume=Decimal("1000"),
                dedupe_key="bad-key",
                last_scanned_at=datetime.now(UTC),
            )
            db.add(bad)
            await db.flush()


@pytest.mark.asyncio
async def test_dismiss_with_reason_and_audit(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, _, alt_supplier, item, baseline_observation, quote_line = await _fixture(db, "dismiss")
    detected = _detected(item, alt_supplier, baseline_observation, quote_line)
    async with with_tenant(db, tenant.id):
        opportunity = await opportunities_service.upsert(db, detected)

    response = await client.post(
        f"/opportunities/{opportunity.id}/dismiss",
        json={"reason": "supplier already switched"},
        headers=_headers(tenant, auth_headers),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "dismissed"
    assert body["dismiss_reason"] == "supplier already switched"

    async with with_tenant(db, tenant.id):
        audit_row = await db.scalar(
            select(AuditLog).where(
                AuditLog.action == "opportunity.dismiss", AuditLog.entity_id == opportunity.id
            )
        )
    assert audit_row is not None


async def _open_opportunity(db: AsyncSession, label: str) -> tuple[Tenant, Opportunity]:
    tenant, _, alt_supplier, item, baseline_observation, quote_line = await _fixture(db, label)
    detected = _detected(item, alt_supplier, baseline_observation, quote_line)
    async with with_tenant(db, tenant.id):
        opportunity = await opportunities_service.upsert(db, detected)
    return tenant, opportunity


@pytest.mark.asyncio
async def test_dismiss_requires_open_status(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, opportunity = await _open_opportunity(db, "dismiss-lost")
    async with with_tenant(db, tenant.id):
        opportunity.status = "lost"
        await db.flush()

    response = await client.post(
        f"/opportunities/{opportunity.id}/dismiss",
        json={"reason": "supplier already switched"},
        headers=_headers(tenant, auth_headers),
    )

    assert response.status_code == 409
    assert response.json()["type"] == "opportunity_not_open"


@pytest.mark.asyncio
async def test_dismiss_rejects_blank_reason(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, opportunity = await _open_opportunity(db, "dismiss-blank")

    response = await client.post(
        f"/opportunities/{opportunity.id}/dismiss",
        json={"reason": "   "},
        headers=_headers(tenant, auth_headers),
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_dismissed_cannot_negotiate(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, opportunity = await _open_opportunity(db, "dismiss-negotiate")

    response = await client.post(
        f"/opportunities/{opportunity.id}/dismiss",
        json={"reason": "  supplier already switched "},
        headers=_headers(tenant, auth_headers),
    )

    body = response.json()
    assert body["dismiss_reason"] == "supplier already switched"
    assert body["can_negotiate"] is False
    assert body["negotiate_block_reason"]


@pytest.mark.asyncio
async def test_opportunity_negotiation_eligibility_uses_supplier_score_policy(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, _, alt_supplier, item, baseline_observation, quote_line = await _fixture(
        db, "eligibility"
    )
    detected = _detected(item, alt_supplier, baseline_observation, quote_line)
    async with with_tenant(db, tenant.id):
        alt_supplier.score = Decimal("55")
        db.add(NegotiationPolicy.new(tenant.id))
        opportunity = await opportunities_service.upsert(db, detected)

    blocked = await client.get(
        f"/opportunities/{opportunity.id}", headers=_headers(tenant, auth_headers)
    )

    assert blocked.status_code == 200
    assert blocked.json()["can_negotiate"] is False
    assert blocked.json()["negotiate_block_reason"] == (
        "Supplier score 55 is below the policy minimum of 60."
    )

    async with with_tenant(db, tenant.id):
        alt_supplier.score = Decimal("74")

    allowed = await client.get(
        f"/opportunities/{opportunity.id}", headers=_headers(tenant, auth_headers)
    )

    assert allowed.status_code == 200
    assert allowed.json()["can_negotiate"] is True
    assert allowed.json()["negotiate_block_reason"] is None


@pytest.mark.gate
@pytest.mark.asyncio
async def test_detail_evidence_chain_order_and_calc_string(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    (
        tenant,
        baseline_supplier,
        alt_supplier,
        item,
        baseline_observation,
        quote_line,
    ) = await _fixture(db, "chain")
    async with with_tenant(db, tenant.id):
        contract = Contract(
            tenant_id=tenant.id,
            supplier_id=baseline_supplier.id,
            effective_at=date(2025, 1, 1),
        )
        db.add(contract)
        await db.flush()
        constraint = ContractConstraint.new(
            tenant_id=tenant.id,
            contract_id=contract.id,
            kind=ConstraintKind.PRICE_ADJUSTMENT,
            value={"index": "CPI", "cap_pct": "0.03"},
            clause_text="Annual adjustment capped at 3%.",
        )
        db.add(constraint)
        await db.flush()

    detected = _detected(
        item,
        alt_supplier,
        baseline_observation,
        quote_line,
        assumptions=("baseline_pack_differs",),
        constraint_id=constraint.id,
    )
    async with with_tenant(db, tenant.id):
        opportunity = await opportunities_service.upsert(db, detected)

    response = await client.get(
        f"/opportunities/{opportunity.id}", headers=_headers(tenant, auth_headers)
    )

    assert response.status_code == 200
    body = response.json()
    chain = body["evidence_chain"]
    assert [entry["role"] for entry in chain] == [
        "baseline",
        "quote",
        "contract",
        "assumption",
        "calc",
    ]
    calc_entry = chain[-1]
    assert calc_entry["quoted_text"] == "(10.00 - 9.00) x 1,000 = 1,000.00 USD/yr"
    contract_entry = chain[2]
    assert contract_entry["quoted_text"] == "Annual adjustment capped at 3%."


@pytest.mark.asyncio
async def test_rescan_updates_in_place_no_duplicates(db: AsyncSession) -> None:
    tenant, _, alt_supplier, item, baseline_observation, quote_line = await _fixture(db, "rescan")
    detected = _detected(
        item, alt_supplier, baseline_observation, quote_line, savings=Decimal("1000")
    )

    async with with_tenant(db, tenant.id):
        [first] = await opportunities_service.reconcile(db, item, [detected])
        updated = replace(detected, identified_savings=Decimal("1500.00"))
        [second] = await opportunities_service.reconcile(db, item, [updated])
        count = await db.scalar(
            select(func.count()).select_from(Opportunity).where(Opportunity.tenant_id == tenant.id)
        )

    assert first.id == second.id
    assert second.identified_savings == Decimal("1500.00")
    assert count == 1


@pytest.mark.asyncio
async def test_no_longer_applicable_dismissed_on_rescan(db: AsyncSession) -> None:
    tenant, _, alt_supplier, item, baseline_observation, quote_line = await _fixture(db, "stale")
    detected = _detected(item, alt_supplier, baseline_observation, quote_line)

    async with with_tenant(db, tenant.id):
        [opportunity] = await opportunities_service.reconcile(db, item, [detected])
        assert opportunity.status == "open"

        still_open = await opportunities_service.reconcile(db, item, [])
        await db.refresh(opportunity)

    assert still_open == []
    assert opportunity.status == "dismissed"
    assert opportunity.dismiss_reason == "no_longer_applicable"


@pytest.mark.asyncio
async def test_cross_tenant_404(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant_a, _, alt_supplier, item, baseline_observation, quote_line = await _fixture(
        db, "cross-a"
    )
    tenant_b = Tenant.new("Opportunity cross-b", f"opp-cross-b-{uuid4().hex[:10]}")
    db.add(tenant_b)
    await db.commit()
    detected = _detected(item, alt_supplier, baseline_observation, quote_line)
    async with with_tenant(db, tenant_a.id):
        opportunity = await opportunities_service.upsert(db, detected)

    response = await client.get(
        f"/opportunities/{opportunity.id}", headers=_headers(tenant_b, auth_headers)
    )

    assert response.status_code == 404


# -- Real seed data: only gloves (ITM-1001) has RFQ quotes or enough paid,
# invoice-linked price history for any #237/#238 detector to fire today.
# Corrugated box, stretch film, labels, sanitizer and pallets have no real
# paid-invoice-linked observations in the seed yet (#239's richer seed data
# lands separately) -- so the scan must create nothing for any of them,
# "no row for pallets" included.
GLOVE_ITEM_NAME = "Nitrile gloves, medium"


@pytest.fixture
async def seeded_tenant(
    engine: AsyncEngine, settings: Settings
) -> AsyncIterator[tuple[AsyncSession, Tenant]]:
    """A freshly seeded Harbor Fresh Foods tenant, committed for real.

    Mirrors ``tests/api/test_compare_api.py``'s fixture.
    """

    migrate_url = str(settings.DATABASE_URL_TEST_MIGRATE or settings.DATABASE_URL_TEST)
    migrate_engine = create_async_engine(_async_database_url(migrate_url), poolclass=NullPool)
    slug = f"opportunities-{uuid4().hex[:12]}"
    try:
        async with AsyncSession(migrate_engine, expire_on_commit=False) as session:
            result = await seed_tenant(slug, session=session)
            tenant = result.tenant
            try:
                yield session, tenant
            finally:
                async with with_tenant(session, tenant.id):
                    # Evidence rows the scan created point at price_observation
                    # and quote_line rows; the delete-guard trigger from the
                    # evidence migration (#235) blocks deleting those out from
                    # under attached evidence, so it goes first.
                    await session.execute(
                        delete(EvidenceLink).where(EvidenceLink.tenant_id == tenant.id)
                    )
                    await session.execute(delete(Evidence).where(Evidence.tenant_id == tenant.id))
                    # #264: scanning now creates a savings_event per identified
                    # opportunity, which foreign-keys to it -- delete first.
                    await session.execute(
                        delete(SavingsEvent).where(SavingsEvent.tenant_id == tenant.id)
                    )
                    await _reset_seeded(session, tenant.id)
                    # Only now: the seeded Bluepeak ask's negotiation pointed at one.
                    await session.execute(
                        delete(Opportunity).where(Opportunity.tenant_id == tenant.id)
                    )
                    await session.execute(
                        delete(SupplierContact).where(SupplierContact.tenant_id == tenant.id)
                    )
                    await session.execute(delete(Supplier).where(Supplier.tenant_id == tenant.id))
                    await session.execute(
                        delete(TenantSettings).where(TenantSettings.tenant_id == tenant.id)
                    )
                    await session.execute(
                        delete(NegotiationPolicy).where(NegotiationPolicy.tenant_id == tenant.id)
                    )
                await session.execute(delete(Tenant).where(Tenant.id == tenant.id))
                await session.commit()
    finally:
        await migrate_engine.dispose()


@pytest.mark.asyncio
async def test_seed_scan_creates_expected_set(
    seeded_tenant: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_tenant

    async with with_tenant(session, tenant.id):
        items = (await session.scalars(select(CanonicalItem))).all()
        for item in items:
            await opportunities_service.scan_item(session, item)

    async with with_tenant(session, tenant.id):
        rows = (
            await session.scalars(select(Opportunity).where(Opportunity.tenant_id == tenant.id))
        ).all()

    names_by_item = {item.id: item.name for item in items}
    kinds = {
        (names_by_item[row.canonical_item_id], row.kind) for row in rows if row.canonical_item_id
    }
    pallets = [name for name, _ in kinds if "pallet" in name.lower()]

    assert pallets == []
    assert ("Nitrile gloves, medium", "cheaper_quote") in kinds
    gloves_row = next(
        row
        for row in rows
        if row.canonical_item_id is not None
        and names_by_item.get(row.canonical_item_id) == GLOVE_ITEM_NAME
    )
    assert gloves_row.confidence in {"verified", "probable"}
    assert gloves_row.identified_savings is not None
    assert gloves_row.identified_savings > 0

    # #467: the Meridian opportunity must size from the mock's declared
    # 120,000-unit annual basis, genuinely source-linked (not the 2,000 units
    # two invoices alone produced), and the money math must still be the
    # deterministic rule -- not a hardcoded number.
    assert gloves_row.annual_volume == Decimal("120000")
    async with with_tenant(session, tenant.id):
        baseline_observation = await session.get(
            PriceObservation, gloves_row.baseline_observation_id
        )
        alternative = await session.get(QuoteLine, gloves_row.alternative_id)
    assert baseline_observation is not None
    assert baseline_observation.normalized_unit_price is not None
    assert alternative is not None
    assert alternative.normalized_unit_price is not None
    expected_savings = identified_savings_of(
        baseline_observation.normalized_unit_price,
        alternative.normalized_unit_price,
        gloves_row.annual_volume,
        gloves_row.currency,
    )
    assert gloves_row.identified_savings == expected_savings


COVERS = [
    "GET /opportunities/{opportunity_id}",
    "POST /opportunities/{opportunity_id}/dismiss",
]


@pytest.mark.asyncio
async def test_negotiating_opportunity_flagged_when_baseline_changes(db: AsyncSession) -> None:
    tenant, _, alt_supplier, item, baseline_observation, quote_line = await _fixture(
        db, "baseline-changed"
    )
    detected = _detected(item, alt_supplier, baseline_observation, quote_line)

    async with with_tenant(db, tenant.id):
        [opportunity] = await opportunities_service.reconcile(db, item, [detected])
        opportunity.status = "negotiating"
        await db.flush()

        await opportunities_service.reconcile(db, item, [])
        await db.refresh(opportunity)
        audits = (
            await db.scalars(
                select(AuditLog.action).where(
                    AuditLog.entity_type == "opportunity", AuditLog.entity_id == opportunity.id
                )
            )
        ).all()
        reviews = (
            await db.scalars(
                select(ReviewItem).where(
                    ReviewItem.subject_type == "opportunity",
                    ReviewItem.subject_id == opportunity.id,
                )
            )
        ).all()

    # Never silently dismissed: still negotiating, but flagged for the buyer.
    assert opportunity.status == "negotiating"
    assert opportunity.baseline_changed_at is not None
    assert "opportunity.baseline_changed" in audits
    assert [review.kind for review in reviews] == ["baseline_changed"]
