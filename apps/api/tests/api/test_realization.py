"""Realization matcher (#265): a later invoice or PO at the agreed price realizes.

Mock SE-80 (docs/product-mock.html): baseline 0.52, agreed 6,240 at 0.468,
realized when INV-9012 at 0.468 arrives. Fixture numbers match
``tests/api/test_savings_stages.py`` and ``tests/api/test_close_negotiation.py``
on purpose.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.db.tenant import with_tenant
from app.jobs.realize_savings import realize_savings as realize_savings_job
from app.models.evidence import EvidenceRole
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem
from app.models.price_observation import PriceObservation, SourceType
from app.models.realization_link import RealizationLink
from app.models.review import ReviewItem
from app.models.savings import SavingsEvent, SavingsStage
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.rules.savings import realized as realized_savings_of
from app.services import evidence as evidence_service
from app.services import realization as realization_service
from app.services import savings_analytics
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

BASELINE_PRICE = Decimal("0.52")
QUANTITY = Decimal("120000")
AGREED_PRICE = Decimal("0.468")
AGREED_SAVINGS = Decimal("6240.00")
AGREED_AT = datetime(2026, 9, 1, tzinfo=UTC)


async def _fixture(
    db: AsyncSession, label: str
) -> tuple[Tenant, Supplier, CanonicalItem, PriceObservation, SavingsEvent]:
    """A tenant with one AGREED savings event at the mock SE-80 numbers."""

    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"Realize {label}", f"realize-{label}-{suffix}")
    db.add(tenant)
    await db.commit()

    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id, name="Meridian Supplies", normalized_name=f"meridian-{suffix}"
        )
        item = CanonicalItem.new(
            tenant_id=tenant.id, name="Nitrile gloves, medium", base_unit="each"
        )
        db.add_all([supplier, item])
        await db.flush()

        baseline_observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=datetime(2026, 6, 1, tzinfo=UTC),
            quoted_price=BASELINE_PRICE,
            quoted_unit="each",
            currency="USD",
        )
        baseline_observation.normalized_unit_price = BASELINE_PRICE
        baseline_observation.normalization_status = "normalized"
        baseline_observation.confidence = "verified"
        db.add(baseline_observation)
        await db.flush()

        savings_event = SavingsEvent.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            baseline_price=BASELINE_PRICE,
            baseline_source=SourceType.INVOICE.value,
            baseline_observation_id=baseline_observation.id,
            baseline_date=baseline_observation.observed_at.date(),
            quantity=QUANTITY,
            currency="USD",
            agreed_price=AGREED_PRICE,
            agreed_savings=AGREED_SAVINGS,
            asked_at=AGREED_AT,
            agreed_at=AGREED_AT,
            status=SavingsStage.AGREED,
        )
        db.add(savings_event)
        await db.flush()

    return tenant, supplier, item, baseline_observation, savings_event


def _observation(  # noqa: PLR0913 -- test helper mirrors all persisted source facts
    tenant: Tenant,
    item: CanonicalItem,
    supplier: Supplier,
    *,
    source_type: SourceType | str = SourceType.INVOICE,
    price: Decimal = AGREED_PRICE,
    quantity: Decimal | None = QUANTITY,
    observed_at: datetime = AGREED_AT + timedelta(days=31),
    normalization_status: str = "normalized",
    confidence: str | None = "verified",
) -> PriceObservation:
    observation = PriceObservation.new(
        tenant_id=tenant.id,
        canonical_item_id=item.id,
        supplier_id=supplier.id,
        source_type=source_type,
        source_id=uuid4(),
        observed_at=observed_at,
        quoted_price=price,
        quoted_unit="each",
        currency="USD",
        quantity=quantity,
    )
    observation.normalization_status = normalization_status
    observation.confidence = confidence
    if normalization_status == "normalized":
        observation.normalized_unit_price = price
    return observation


async def _run_job(db: AsyncSession, tenant: Tenant, observation_ids: Sequence[UUID]) -> None:
    async with with_tenant(db, tenant.id):
        await realize_savings_job(db, {"observation_ids": [str(i) for i in observation_ids]})


@pytest.mark.asyncio
async def test_invoice_at_agreed_price_realizes_with_invoice_ref(db: AsyncSession) -> None:
    tenant, supplier, item, _baseline, event = await _fixture(db, "invoice-ref")
    async with with_tenant(db, tenant.id):
        observation = _observation(tenant, item, supplier)
        db.add(observation)
        await db.flush()
        observation_id = observation.id
        source_id = observation.source_id

    await _run_job(db, tenant, [observation_id])

    async with with_tenant(db, tenant.id):
        await db.refresh(event)
        expected = realized_savings_of(BASELINE_PRICE, AGREED_PRICE, QUANTITY, "USD")
        assert event.status == SavingsStage.REALIZED.value
        assert event.realized_price == AGREED_PRICE
        assert event.realized_savings == expected
        assert event.realized_at is not None
        assert source_id in event.invoice_ids


@pytest.mark.asyncio
async def test_higher_price_creates_review_not_realized(db: AsyncSession) -> None:
    tenant, supplier, item, _baseline, event = await _fixture(db, "higher-price")
    higher_price = Decimal("0.50")
    async with with_tenant(db, tenant.id):
        observation = _observation(tenant, item, supplier, price=higher_price)
        db.add(observation)
        await db.flush()
        observation_id = observation.id

    await _run_job(db, tenant, [observation_id])

    async with with_tenant(db, tenant.id):
        await db.refresh(event)
        assert event.status == SavingsStage.AGREED.value
        assert event.realized_price is None
        assert event.realized_savings is None
        reviews = (
            await db.scalars(
                select(ReviewItem).where(
                    ReviewItem.kind == "other",
                    ReviewItem.subject_type == "savings_event",
                    ReviewItem.subject_id == event.id,
                )
            )
        ).all()
        assert len(reviews) == 1
        assert "agreed_price_not_honoured" in reviews[0].reason
        assert "0.468" in reviews[0].reason
        assert "0.50" in reviews[0].reason


@pytest.mark.asyncio
async def test_tolerance_0_5pct(db: AsyncSession) -> None:
    tenant, supplier, item, _baseline, event = await _fixture(db, "tolerance")
    at_tolerance = AGREED_PRICE * Decimal("1.005")  # 0.470340, exactly the 0.5% ceiling
    above_tolerance = Decimal("0.470341")

    async with with_tenant(db, tenant.id):
        within = _observation(
            tenant, item, supplier, price=at_tolerance, observed_at=AGREED_AT + timedelta(days=10)
        )
        db.add(within)
        await db.flush()
        within_id = within.id

    await _run_job(db, tenant, [within_id])
    async with with_tenant(db, tenant.id):
        await db.refresh(event)
        assert event.status == SavingsStage.REALIZED.value

    async with with_tenant(db, tenant.id):
        beyond = _observation(
            tenant,
            item,
            supplier,
            price=above_tolerance,
            observed_at=AGREED_AT + timedelta(days=20),
        )
        db.add(beyond)
        await db.flush()
        beyond_id = beyond.id
        realized_savings_before = event.realized_savings

    await _run_job(db, tenant, [beyond_id])
    async with with_tenant(db, tenant.id):
        await db.refresh(event)
        assert event.realized_savings == realized_savings_before
        reviews = (
            await db.scalars(
                select(ReviewItem).where(
                    ReviewItem.subject_type == "savings_event", ReviewItem.subject_id == event.id
                )
            )
        ).all()
        assert len(reviews) == 1


@pytest.mark.asyncio
async def test_accumulates_across_invoices_no_double_count(db: AsyncSession) -> None:
    tenant, supplier, item, _baseline, event = await _fixture(db, "accumulate")
    async with with_tenant(db, tenant.id):
        first = _observation(
            tenant,
            item,
            supplier,
            quantity=Decimal("30000"),
            observed_at=AGREED_AT + timedelta(days=10),
        )
        second = _observation(
            tenant,
            item,
            supplier,
            quantity=Decimal("40000"),
            observed_at=AGREED_AT + timedelta(days=40),
        )
        db.add_all([first, second])
        await db.flush()
        first_id, second_id = first.id, second.id

    await _run_job(db, tenant, [first_id])
    async with with_tenant(db, tenant.id):
        await db.refresh(event)
        after_first = event.realized_savings
        expected_first = realized_savings_of(BASELINE_PRICE, AGREED_PRICE, Decimal("30000"), "USD")
        assert after_first == expected_first

    # A re-run over the same observation must not double count.
    await _run_job(db, tenant, [first_id])
    async with with_tenant(db, tenant.id):
        await db.refresh(event)
        assert event.realized_savings == after_first
        links = (
            await db.scalars(
                select(RealizationLink).where(RealizationLink.observation_id == first_id)
            )
        ).all()
        assert len(links) == 1

    await _run_job(db, tenant, [second_id])
    async with with_tenant(db, tenant.id):
        await db.refresh(event)
        expected_total = realized_savings_of(BASELINE_PRICE, AGREED_PRICE, Decimal("70000"), "USD")
        assert event.realized_savings == expected_total
        assert event.status == SavingsStage.REALIZED.value


@pytest.mark.asyncio
async def test_quote_observation_ignored(db: AsyncSession) -> None:
    tenant, supplier, item, _baseline, event = await _fixture(db, "quote-ignored")
    async with with_tenant(db, tenant.id):
        quote_observation = _observation(tenant, item, supplier, source_type=SourceType.QUOTE)
        db.add(quote_observation)
        await db.flush()
        matched = await realization_service.match(db, quote_observation)
        assert matched is None
        quote_id = quote_observation.id

    await _run_job(db, tenant, [quote_id])
    async with with_tenant(db, tenant.id):
        await db.refresh(event)
        assert event.status == SavingsStage.AGREED.value
        assert event.realized_savings is None


@pytest.mark.asyncio
async def test_unresolved_observation_ignored(db: AsyncSession) -> None:
    tenant, supplier, item, _baseline, event = await _fixture(db, "unresolved-ignored")
    async with with_tenant(db, tenant.id):
        unresolved = _observation(
            tenant,
            item,
            supplier,
            normalization_status="unresolved",
            confidence="unverified",
        )
        probable = _observation(
            tenant,
            item,
            supplier,
            confidence="probable",
            observed_at=AGREED_AT + timedelta(days=11),
        )
        db.add_all([unresolved, probable])
        await db.flush()
        assert await realization_service.match(db, unresolved) is None
        assert await realization_service.match(db, probable) is None
        ids = [unresolved.id, probable.id]

    await _run_job(db, tenant, ids)
    async with with_tenant(db, tenant.id):
        await db.refresh(event)
        assert event.status == SavingsStage.AGREED.value
        assert event.realized_savings is None


@pytest.mark.asyncio
async def test_po_observation_realizes_and_links_source(db: AsyncSession) -> None:
    tenant, supplier, item, _baseline, event = await _fixture(db, "po-realizes")
    async with with_tenant(db, tenant.id):
        po_observation = _observation(tenant, item, supplier, source_type=SourceType.PO)
        db.add(po_observation)
        await db.flush()
        observation_id = po_observation.id

    await _run_job(db, tenant, [observation_id])

    async with with_tenant(db, tenant.id):
        await db.refresh(event)
        assert event.status == SavingsStage.REALIZED.value
        link = await db.scalar(
            select(RealizationLink).where(RealizationLink.observation_id == observation_id)
        )
        assert link is not None
        assert link.source_type == SourceType.PO.value
        assert link.event_id == event.id


@pytest.mark.asyncio
async def test_seed_inv_9012_realizes_se_80(db: AsyncSession) -> None:
    """Mock SE-80: INV-9012 at 0.468 for gloves from Meridian realizes it."""

    tenant, supplier, item, _baseline, event = await _fixture(db, "se-80")
    async with with_tenant(db, tenant.id):
        inv_9012 = _observation(
            tenant,
            item,
            supplier,
            price=AGREED_PRICE,
            observed_at=datetime(2026, 10, 2, tzinfo=UTC),
        )
        db.add(inv_9012)
        await db.flush()
        observation_id = inv_9012.id
        invoice_ref = inv_9012.source_id

    await _run_job(db, tenant, [observation_id])

    async with with_tenant(db, tenant.id):
        await db.refresh(event)
        expected = realized_savings_of(BASELINE_PRICE, AGREED_PRICE, QUANTITY, "USD")
        assert event.status == SavingsStage.REALIZED.value
        assert event.realized_price == AGREED_PRICE
        assert event.realized_savings == expected
        assert invoice_ref in event.invoice_ids


@pytest.mark.asyncio
async def test_realized_event_has_invoice_evidence(db: AsyncSession) -> None:
    """#610: realizing writes an evidence row naming the invoice, returned with the event."""

    tenant, supplier, item, _baseline, event = await _fixture(db, "invoice-evidence")
    async with with_tenant(db, tenant.id):
        invoice = Invoice.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            invoice_number="INV-9012",
            issued_at=datetime(2026, 10, 2, tzinfo=UTC).date(),
            currency="USD",
        )
        db.add(invoice)
        await db.flush()
        line = InvoiceLine.new(
            tenant_id=tenant.id,
            invoice_id=invoice.id,
            line_no=1,
            description="Nitrile gloves, medium",
            quantity=QUANTITY,
            unit="each",
            unit_price=AGREED_PRICE,
        )
        db.add(line)
        await db.flush()
        observation = _observation(
            tenant, item, supplier, observed_at=datetime(2026, 10, 2, tzinfo=UTC)
        )
        observation.source_id = line.id
        db.add(observation)
        await db.flush()
        observation_id = observation.id

    await _run_job(db, tenant, [observation_id])

    async with with_tenant(db, tenant.id):
        chain = await evidence_service.build_chain(db, "savings_event", event.id)
        realization = [item for item in chain if item.role is EvidenceRole.REALIZATION]
        assert len(realization) == 1
        assert realization[0].source_id == observation_id

        rows = await savings_analytics.events(db)
        refs = [ref for ref in rows[0].evidence if ref.role is EvidenceRole.REALIZATION]
        assert len(refs) == 1
        assert refs[0].reference == "INV-9012"
        assert refs[0].date == datetime(2026, 10, 2, tzinfo=UTC).date()
        assert refs[0].supplier_name == "Meridian Supplies"
        assert refs[0].href == f"/items/{item.id}"

    # A re-run over the same observation writes no second evidence row.
    await _run_job(db, tenant, [observation_id])
    async with with_tenant(db, tenant.id):
        chain = await evidence_service.build_chain(db, "savings_event", event.id)
        assert len([i for i in chain if i.role is EvidenceRole.REALIZATION]) == 1


__all__: list[str] = []

COVERS: list[str] = []
