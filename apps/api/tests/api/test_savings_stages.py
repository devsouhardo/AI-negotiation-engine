"""Savings event stage transitions: identified, asked, agreed, realized (#264).

Mock SE-80 (docs/product-mock.html): baseline 0.52, identified 3,840 at 0.488,
asked on send, agreed 6,240 at 0.468, realized when INV-9012 at 0.468 arrives.
These numbers -- and 120,000 as the annual volume that produces them -- match
``tests/api/test_close_negotiation.py``'s fixture on purpose.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.db.tenant import with_tenant
from app.errors import Conflict, Forbidden
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation
from app.models.opportunity import Opportunity
from app.models.price_observation import PriceObservation, SourceType
from app.models.savings import SavingsEvent, SavingsStage
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.rules.savings import agreed as agreed_savings_of
from app.rules.savings import realized as realized_savings_of
from app.schemas.savings import SavingsEventPatch
from app.services import opportunities as opportunities_service
from app.services import realization as realization_service
from app.services import savings as savings_service
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

BASELINE_PRICE = Decimal("0.52")
QUANTITY = Decimal("120000")
IDENTIFIED_SAVINGS = Decimal("3840.00")
AGREED_PRICE = Decimal("0.468")
AGREED_SAVINGS = Decimal("6240.00")


async def _fixture(
    db: AsyncSession, label: str
) -> tuple[Tenant, Supplier, CanonicalItem, PriceObservation]:
    """A tenant with one supplier, one item and one normalized baseline price."""

    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"Savings {label}", f"savings-{label}-{suffix}")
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
        db.add(baseline_observation)
        await db.flush()

    return tenant, supplier, item, baseline_observation


def _detected(  # noqa: PLR0913 -- test helper mirrors the Detected constructor
    item: CanonicalItem,
    supplier: Supplier,
    baseline_observation: PriceObservation,
    *,
    kind: str = "cheaper_quote",
    savings: Decimal = IDENTIFIED_SAVINGS,
    confidence: str = "verified",
) -> opportunities_service.Detected:
    return opportunities_service.Detected(
        kind=kind,
        canonical_item_id=item.id,
        supplier_id=supplier.id,
        baseline_observation_id=baseline_observation.id,
        alternative_type="price_observation",
        alternative_id=baseline_observation.id,
        identified_savings=savings,
        currency="USD",
        annual_volume=QUANTITY,
        confidence=confidence,
        calc_text="(0.52 - 0.488) x 120,000 = 3,840.00 USD/yr",
        assumptions=(),
    )


def _savings_event(  # noqa: PLR0913 -- test helper mirrors the constructor it wraps
    tenant: Tenant,
    item: CanonicalItem,
    supplier: Supplier,
    baseline_observation: PriceObservation,
    *,
    negotiation_id: UUID | None = None,
    status: SavingsStage = SavingsStage.IDENTIFIED,
    asked_at: datetime | None = None,
    agreed_at: datetime | None = None,
    agreed_price: Decimal | None = None,
    agreed_savings: Decimal | None = None,
) -> SavingsEvent:
    return SavingsEvent.new(
        tenant_id=tenant.id,
        canonical_item_id=item.id,
        supplier_id=supplier.id,
        negotiation_id=negotiation_id,
        baseline_price=BASELINE_PRICE,
        baseline_source="invoice",
        baseline_observation_id=baseline_observation.id,
        baseline_date=baseline_observation.observed_at.date(),
        quantity=QUANTITY,
        currency="USD",
        identified_savings=IDENTIFIED_SAVINGS,
        identified_at=datetime.now(UTC),
        asked_at=asked_at,
        agreed_at=agreed_at,
        agreed_price=agreed_price,
        agreed_savings=agreed_savings,
        status=status,
    )


@pytest.mark.gate
async def test_identified_on_opportunity_creation_verified_and_probable(
    db: AsyncSession,
) -> None:
    """#241's upsert now calls mark_identified for both verified and probable."""

    tenant, supplier, item, baseline_observation = await _fixture(db, "identified")

    async with with_tenant(db, tenant.id):
        verified = await opportunities_service.upsert(
            db, _detected(item, supplier, baseline_observation, confidence="verified")
        )
        probable = await opportunities_service.upsert(
            db,
            _detected(
                item,
                supplier,
                baseline_observation,
                kind="anomaly",
                confidence="probable",
                savings=Decimal("1200.00"),
            ),
        )

        verified_event = await db.scalar(
            select(SavingsEvent).where(SavingsEvent.opportunity_id == verified.id)
        )
        probable_event = await db.scalar(
            select(SavingsEvent).where(SavingsEvent.opportunity_id == probable.id)
        )

    assert verified_event is not None
    assert verified_event.status == SavingsStage.IDENTIFIED.value
    assert verified_event.confidence == "verified"
    assert verified_event.identified_savings == IDENTIFIED_SAVINGS
    assert verified_event.identified_at is not None

    assert probable_event is not None
    assert probable_event.status == SavingsStage.IDENTIFIED.value
    assert probable_event.confidence == "probable"
    assert probable_event.identified_savings == Decimal("1200.00")


async def test_unverified_creates_no_event(db: AsyncSession) -> None:
    """An unverified opportunity carries no identified_savings and gets no event."""

    tenant, supplier, item, baseline_observation = await _fixture(db, "unverified")

    async with with_tenant(db, tenant.id):
        opportunity = Opportunity.new(
            tenant_id=tenant.id,
            kind="cheaper_quote",
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            baseline_observation_id=baseline_observation.id,
            alternative_type="price_observation",
            alternative_id=baseline_observation.id,
            confidence="unverified",
            identified_savings=None,
            currency="USD",
            annual_volume=QUANTITY,
            dedupe_key=f"unverified-{uuid4()}",
            last_scanned_at=datetime.now(UTC),
        )
        db.add(opportunity)
        await db.flush()

        result = await savings_service.mark_identified(db, opportunity)
        count = await db.scalar(
            select(func.count())
            .select_from(SavingsEvent)
            .where(SavingsEvent.opportunity_id == opportunity.id)
        )

    assert result is None
    assert count == 0


@pytest.mark.gate
async def test_asked_on_send_and_on_mark_sent(db: AsyncSession) -> None:
    """mark_asked moves identified -> asked; a second call is illegal, not a re-ask."""

    tenant, supplier, item, baseline_observation = await _fixture(db, "asked")

    async with with_tenant(db, tenant.id):
        user = AppUser(auth_user_id=f"asked-user-{tenant.id}", email=f"asked-{tenant.id}@x.test")
        db.add(user)
        await db.flush()

        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,
            currency="USD",
        )
        db.add(negotiation)
        await db.flush()

        savings_event = _savings_event(
            tenant, item, supplier, baseline_observation, negotiation_id=negotiation.id
        )
        db.add(savings_event)
        await db.flush()

        updated = await savings_service.mark_asked(db, negotiation)

        # #256's mailto mark-sent hook will call mark_asked the same way once
        # it exists -- a second real send is a stage collapse and is illegal.
        with pytest.raises(Conflict):
            await savings_service.mark_asked(db, negotiation)

    assert updated.status == SavingsStage.ASKED.value
    assert updated.asked_at is not None


@pytest.mark.gate
async def test_agreed_computes_6240(db: AsyncSession) -> None:
    """SE-80: baseline 0.52 x 120,000 at agreed 0.468 is 6,240.00."""

    tenant, supplier, item, baseline_observation = await _fixture(db, "agreed")

    async with with_tenant(db, tenant.id):
        savings_event = _savings_event(
            tenant,
            item,
            supplier,
            baseline_observation,
            status=SavingsStage.ASKED,
            asked_at=datetime.now(UTC),
        )
        db.add(savings_event)
        await db.flush()

        savings_delta = agreed_savings_of(BASELINE_PRICE, AGREED_PRICE, QUANTITY, "USD")
        updated = await savings_service.mark_agreed(
            db,
            savings_event,
            agreed_price=AGREED_PRICE,
            agreed_savings=savings_delta,
            evidence_ids=[],
            approval_id=None,
        )

    assert savings_delta == AGREED_SAVINGS
    assert updated.status == SavingsStage.AGREED.value
    assert updated.agreed_savings == AGREED_SAVINGS
    assert updated.identified_savings == IDENTIFIED_SAVINGS


@pytest.mark.gate
async def test_realized_only_via_matcher_module(db: AsyncSession) -> None:
    """mark_realized refuses any caller but app.services.realization."""

    tenant, supplier, item, baseline_observation = await _fixture(db, "realized")

    async with with_tenant(db, tenant.id):
        agreed_at = datetime.now(UTC)
        savings_event = _savings_event(
            tenant,
            item,
            supplier,
            baseline_observation,
            status=SavingsStage.AGREED,
            asked_at=agreed_at,
            agreed_at=agreed_at,
            agreed_price=AGREED_PRICE,
            agreed_savings=AGREED_SAVINGS,
        )
        db.add(savings_event)
        await db.flush()

        with pytest.raises(Forbidden):
            await savings_service.mark_realized(
                db,
                savings_event,
                realized_price=AGREED_PRICE,
                quantity=Decimal("10000"),
                invoice_ids=[uuid4()],
            )

        invoice_observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=agreed_at + timedelta(days=1),
            quoted_price=AGREED_PRICE,
            quoted_unit="each",
            currency="USD",
            quantity=Decimal("10000"),
        )
        invoice_observation.normalized_unit_price = AGREED_PRICE
        invoice_observation.normalization_status = "normalized"
        invoice_observation.confidence = "verified"
        db.add(invoice_observation)
        await db.flush()

        matched = await realization_service.match(db, invoice_observation)
        assert matched is not None
        assert matched.id == savings_event.id

        updated = await realization_service.apply(db, matched, invoice_observation)
        assert updated is not None

    expected = realized_savings_of(BASELINE_PRICE, AGREED_PRICE, Decimal("10000"), "USD")
    assert updated.status == SavingsStage.REALIZED.value
    assert updated.realized_savings == expected


@pytest.mark.gate
def test_api_cannot_set_realized_422() -> None:
    """No PATCH schema field ever accepts realized_price, realized_savings or status."""

    with pytest.raises(ValidationError):
        SavingsEventPatch.model_validate({"realized_price": "0.468"})
    with pytest.raises(ValidationError):
        SavingsEventPatch.model_validate({"realized_savings": "6240.00"})
    with pytest.raises(ValidationError):
        SavingsEventPatch.model_validate({"status": "realized"})

    # The one field a human may adjust still validates cleanly.
    SavingsEventPatch.model_validate({"target_price": "0.47"})


@pytest.mark.gate
async def test_amounts_independent_identified_not_recomputed(db: AsyncSession) -> None:
    """A later rescan changes the opportunity's number, never the event's."""

    tenant, supplier, item, baseline_observation = await _fixture(db, "immutable")

    async with with_tenant(db, tenant.id):
        detected = _detected(item, supplier, baseline_observation)
        opportunity = await opportunities_service.upsert(db, detected)

        savings_event = await db.scalar(
            select(SavingsEvent).where(SavingsEvent.opportunity_id == opportunity.id)
        )
        assert savings_event is not None
        assert savings_event.identified_savings == IDENTIFIED_SAVINGS

        rescanned = replace(detected, identified_savings=Decimal("5000.00"))
        await opportunities_service.upsert(db, rescanned)
        await db.refresh(opportunity)
        await db.refresh(savings_event)

        count = await db.scalar(
            select(func.count())
            .select_from(SavingsEvent)
            .where(SavingsEvent.opportunity_id == opportunity.id)
        )

    assert opportunity.identified_savings == Decimal("5000.00")
    assert savings_event.identified_savings == IDENTIFIED_SAVINGS
    assert count == 1


COVERS: list[str] = []
