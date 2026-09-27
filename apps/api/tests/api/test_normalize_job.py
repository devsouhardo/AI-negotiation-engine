"""Database tests for the deterministic normalization job."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.db.tenant import with_tenant
from app.jobs.normalize import normalize_observations
from app.models.fx import FxOverride, FxRate
from app.models.item import CanonicalItem, ItemPack
from app.models.job import Job
from app.models.price_observation import PriceObservation
from app.models.quote import QuoteLine, QuoteStatus, SupplierQuote
from app.models.review import ReviewItem
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.services.normalization import enqueue_renormalize
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"Normalize {label} {suffix}", f"normalize-{label}-{suffix}")
    db.add(tenant)
    await db.commit()
    return tenant


async def _item_supplier(
    db: AsyncSession,
    tenant: Tenant,
    *,
    base_unit: str = "each",
) -> tuple[CanonicalItem, Supplier]:
    async with with_tenant(db, tenant.id):
        item = CanonicalItem.new(
            tenant_id=tenant.id,
            name=f"Gloves {uuid4().hex[:8]}",
            base_unit=base_unit,
        )
        supplier = Supplier.new(
            tenant_id=tenant.id,
            name=f"Supplier {uuid4().hex[:8]}",
            normalized_name=uuid4().hex,
        )
        db.add_all([item, supplier, TenantSettings.new(tenant.id)])
        await db.flush()
    return item, supplier


def _observation(  # noqa: PLR0913 -- test helper mirrors all persisted source facts
    tenant: Tenant,
    item: CanonicalItem,
    supplier: Supplier,
    *,
    price: str,
    unit: str = "each",
    pack_id: UUID | None = None,
    quantity: str = "1000",
    currency: str = "USD",
    tax_included: bool | None = False,
    tax_rate: str | None = "0",
    freight: str = "0",
    incoterm: str = "DAP",
    observed: date = date(2026, 9, 15),
) -> PriceObservation:
    return PriceObservation.new(
        tenant_id=tenant.id,
        canonical_item_id=item.id,
        supplier_id=supplier.id,
        source_type="invoice",
        source_id=uuid4(),
        observed_at=datetime.combine(observed, datetime.min.time(), tzinfo=UTC),
        quoted_price=Decimal(price),
        quoted_unit=unit,
        item_pack_id=pack_id,
        quantity=Decimal(quantity) if quantity is not None else None,
        currency=currency,
        tax_included=tax_included,
        tax_rate=None if tax_rate is None else Decimal(tax_rate),
        freight_amount=Decimal(freight),
        incoterm=incoterm,
    )


async def _run(
    db: AsyncSession,
    tenant: Tenant,
    payload: dict[str, object],
) -> None:
    async with with_tenant(db, tenant.id):
        await normalize_observations(db, payload)


@pytest.mark.asyncio
async def test_pending_rows_normalized_with_values_from_rule(db: AsyncSession) -> None:
    tenant = await _tenant(db, "values")
    item, supplier = await _item_supplier(db, tenant)
    async with with_tenant(db, tenant.id):
        pack = ItemPack.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            pack_name="box",
            units_per_pack=Decimal("100"),
        )
        pack.confirmed = True
        observation = _observation(
            tenant,
            item,
            supplier,
            price="48.00",
            unit="box",
            pack_id=pack.id,
        )
        db.add_all([pack, observation])
        await db.flush()

    await _run(db, tenant, {"observation_ids": [str(observation.id)]})
    async with with_tenant(db, tenant.id):
        await db.refresh(observation)
        assert observation.normalization_status == "normalized"
        assert observation.normalized_unit_price == Decimal("0.480000")
        assert observation.assumptions == []
        assert observation.unresolved_reasons == []
        assert observation.confidence == "verified"
        assert observation.normalized_at is not None


@pytest.mark.asyncio
async def test_a_later_quote_rescans_the_item_after_the_first_scan_ran(db: AsyncSession) -> None:
    """The scan key used to be permanent per item: a second quote never got its own scan."""

    tenant = await _tenant(db, "rescan")
    item, supplier = await _item_supplier(db, tenant)
    scan_key = f"scan_opportunities:canonical_item:{item.id}"

    async def scans() -> list[Job]:
        rows = await db.scalars(select(Job).where(Job.idempotency_key.startswith(scan_key)))
        return list(rows.all())

    for price in ("48.00", "47.00"):
        async with with_tenant(db, tenant.id):
            observation = _observation(tenant, item, supplier, price=price)
            db.add(observation)
            await db.flush()
        await _run(db, tenant, {"observation_ids": [str(observation.id)]})
        async with with_tenant(db, tenant.id):
            for scan in await scans():
                scan.status = "done"
            await db.flush()

    async with with_tenant(db, tenant.id):
        assert len(await scans()) == 2


@pytest.mark.asyncio
async def test_unresolved_pack_creates_review_item_once(db: AsyncSession) -> None:
    tenant = await _tenant(db, "pack-review")
    item, supplier = await _item_supplier(db, tenant)
    async with with_tenant(db, tenant.id):
        pack = ItemPack.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            pack_name="case",
            units_per_pack=Decimal("1000"),
        )
        observation = _observation(
            tenant,
            item,
            supplier,
            price="470.00",
            unit="case",
            pack_id=pack.id,
        )
        db.add_all([pack, observation])
        await db.flush()

    payload: dict[str, object] = {"observation_ids": [str(observation.id)]}
    await _run(db, tenant, payload)
    await _run(db, tenant, payload)
    async with with_tenant(db, tenant.id):
        await db.refresh(observation)
        reviews = (
            await db.scalars(
                select(ReviewItem).where(
                    ReviewItem.kind == "pack_unresolved",
                    ReviewItem.subject_id == pack.id,
                )
            )
        ).all()
        assert observation.normalization_status == "unresolved"
        assert observation.unresolved_reasons == ["pack_unconfirmed"]
        assert len(reviews) == 1


@pytest.mark.asyncio
async def test_pack_confirm_enqueues_renormalize_and_resolves(db: AsyncSession) -> None:
    tenant = await _tenant(db, "pack-confirm")
    item, supplier = await _item_supplier(db, tenant)
    async with with_tenant(db, tenant.id):
        pack = ItemPack.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            pack_name="case",
            units_per_pack=Decimal("1000"),
        )
        observation = _observation(
            tenant,
            item,
            supplier,
            price="470.00",
            unit="case",
            pack_id=pack.id,
        )
        db.add_all([pack, observation])
        await db.flush()
        await normalize_observations(db, {"observation_ids": [str(observation.id)]})
        pack.confirmed = True
        await db.flush()
        queued = await enqueue_renormalize(db, canonical_item_id=item.id)
        assert queued is not None
        assert queued.payload == {"canonical_item_id": str(item.id)}

    await _run(db, tenant, {"canonical_item_id": str(item.id)})
    async with with_tenant(db, tenant.id):
        await db.refresh(observation)
        assert observation.normalization_status == "normalized"
        assert observation.normalized_unit_price == Decimal("0.470000")


@pytest.mark.asyncio
async def test_renormalize_dedupes_only_while_a_run_is_queued(db: AsyncSession) -> None:
    """A second same-day change reruns once the first run finished; a double request does not."""

    tenant = await _tenant(db, "rerun")
    item, _supplier = await _item_supplier(db, tenant)
    async with with_tenant(db, tenant.id):
        first = await enqueue_renormalize(db, canonical_item_id=item.id)
        assert first is not None
        assert await enqueue_renormalize(db, canonical_item_id=item.id) is None
        first.status = "done"
        await db.flush()
        second = await enqueue_renormalize(db, canonical_item_id=item.id)
        assert second is not None
        assert second.idempotency_key != first.idempotency_key
        assert await enqueue_renormalize(db, canonical_item_id=item.id) is None


@pytest.mark.asyncio
async def test_fx_override_renormalizes_currency_rows(db: AsyncSession) -> None:
    tenant = await _tenant(db, "fx-override")
    item, supplier = await _item_supplier(db, tenant)
    async with with_tenant(db, tenant.id):
        override = FxOverride.new(
            tenant_id=tenant.id,
            currency="EUR",
            rate_to_base=Decimal("1.09"),
            valid_from=date(2026, 9, 15),
        )
        observation = _observation(
            tenant,
            item,
            supplier,
            price="100.00",
            currency="EUR",
        )
        db.add_all([override, observation])
        await db.flush()

    await _run(db, tenant, {"observation_ids": [str(observation.id)]})
    async with with_tenant(db, tenant.id):
        await db.refresh(observation)
        assert observation.normalized_unit_price == Decimal("109.000000")
        override.rate_to_base = Decimal("1.10")
        await db.flush()
        queued = await enqueue_renormalize(db, currency="EUR")
        assert queued is not None

    await _run(db, tenant, {"currency": "EUR"})
    async with with_tenant(db, tenant.id):
        await db.refresh(observation)
        assert observation.normalized_unit_price == Decimal("110.000000")


@pytest.mark.asyncio
async def test_quote_line_persists_fx_rate_and_date(db: AsyncSession) -> None:
    """A currency quote line stores the FX rate and date normalize() used, not just the price."""

    tenant = await _tenant(db, "quote-fx")
    item, supplier = await _item_supplier(db, tenant)
    rate_date = date(2026, 9, 15)

    async with with_tenant(db, tenant.id):
        db.add(FxRate(rate_date=rate_date, quote="USD", rate=Decimal("1.09")))
        quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            quoted_at=rate_date,
            currency="EUR",
            status=QuoteStatus.EXTRACTED,
        )
        db.add(quote)
        await db.flush()
        line = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=quote.id,
            line_no=1,
            supplier_description=item.name,
            canonical_item_id=item.id,
            quoted_price=Decimal("2.00"),
            quoted_unit="each",
            currency="EUR",
            tax_included=False,
            effective_date=rate_date,
        )
        db.add(line)
        await db.flush()

    await _run(db, tenant, {"observation_ids": [str(line.id)]})
    async with with_tenant(db, tenant.id):
        await db.refresh(line)
        assert line.normalization_status == "normalized"
        assert line.normalized_unit_price == Decimal("2.180000")
        assert line.fx_rate == Decimal("1.090000")
        assert line.fx_rate_date == rate_date


@pytest.mark.asyncio
async def test_batching_and_continuation(db: AsyncSession) -> None:
    tenant = await _tenant(db, "batch")
    item, supplier = await _item_supplier(db, tenant)
    observations: list[PriceObservation] = []
    async with with_tenant(db, tenant.id):
        for _index in range(501):
            observations.append(
                _observation(
                    tenant,
                    item,
                    supplier,
                    price="1.00",
                    quantity="1",
                    observed=date(2026, 1, 1),
                )
            )
        db.add_all(observations)
        await db.flush()

    await _run(db, tenant, {"all_pending": True})
    async with with_tenant(db, tenant.id):
        pending = int(
            await db.scalar(
                select(func.count(PriceObservation.id)).where(
                    PriceObservation.normalization_status == "pending"
                )
            )
            or 0
        )
        continuation = (
            await db.scalars(
                select(Job).where(
                    Job.name == "normalize_observations",
                    Job.status == "queued",
                )
            )
        ).all()
        assert pending == 1
        assert len(continuation) == 1
        assert continuation[0].payload == {"observation_ids": [str(observations[-1].id)]}


@pytest.mark.asyncio
async def test_stale_flag_when_fx_missing_today(db: AsyncSession) -> None:
    tenant = await _tenant(db, "stale")
    item, supplier = await _item_supplier(db, tenant)
    async with with_tenant(db, tenant.id):
        observation = _observation(
            tenant,
            item,
            supplier,
            price="2.50",
            currency="ZZZ",
        )
        observation.normalized_unit_price = Decimal("2.000000")
        observation.normalization_status = "normalized"
        db.add(observation)
        await db.flush()

    await _run(db, tenant, {"observation_ids": [str(observation.id)]})
    async with with_tenant(db, tenant.id):
        await db.refresh(observation)
        assert observation.normalization_status == "normalized"
        assert observation.normalized_unit_price == Decimal("2.000000")
        assert observation.stale is True
        assert observation.unresolved_reasons == ["fx_unavailable"]


@pytest.mark.asyncio
async def test_seed_gloves_rows_match_mock_values(db: AsyncSession) -> None:
    tenant = await _tenant(db, "gloves")
    item, apex = await _item_supplier(db, tenant)
    async with with_tenant(db, tenant.id):
        meridian = Supplier.new(
            tenant_id=tenant.id,
            name="Meridian Supplies",
            normalized_name="meridian-supplies",
        )
        crestline = Supplier.new(
            tenant_id=tenant.id,
            name="Crestline Distribution",
            normalized_name="crestline-distribution",
        )
        box = ItemPack.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            pack_name="box",
            units_per_pack=Decimal("100"),
        )
        box.confirmed = True
        case = ItemPack.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            pack_name="case",
            units_per_pack=Decimal("1000"),
        )
        db.add_all([meridian, crestline, box, case])
        await db.flush()
        apex_row = _observation(
            tenant,
            item,
            apex,
            price="48.00",
            unit="box",
            pack_id=box.id,
        )
        meridian_row = _observation(
            tenant,
            item,
            meridian,
            price="0.55",
            tax_included=True,
            tax_rate="0.20",
            freight="30.00",
            incoterm="EXW",
        )
        crestline_row = _observation(
            tenant,
            item,
            crestline,
            price="470.00",
            unit="case",
            pack_id=case.id,
        )
        db.add_all([apex_row, meridian_row, crestline_row])
        await db.flush()

    await _run(
        db,
        tenant,
        {"observation_ids": [str(row.id) for row in (apex_row, meridian_row, crestline_row)]},
    )
    async with with_tenant(db, tenant.id):
        await db.refresh(apex_row)
        await db.refresh(meridian_row)
        await db.refresh(crestline_row)
        assert apex_row.normalized_unit_price == Decimal("0.480000")
        assert meridian_row.normalized_unit_price == Decimal("0.488333")
        assert crestline_row.normalization_status == "unresolved"
        case.confirmed = True
        await db.flush()

    await _run(db, tenant, {"canonical_item_id": str(item.id)})
    async with with_tenant(db, tenant.id):
        await db.refresh(crestline_row)
        assert crestline_row.normalization_status == "normalized"
        assert crestline_row.normalized_unit_price == Decimal("0.470000")


__all__: list[str] = []

COVERS: list[str] = []
