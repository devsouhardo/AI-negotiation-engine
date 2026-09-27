"""Supplier-score job integration tests."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.db.tenant import with_tenant
from app.jobs.supplier_score import supplier_score
from app.models.audit import AuditLog
from app.models.enums import LineType
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem, CatalogItem
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.purchase import PurchaseOrder, PurchaseOrderLine
from app.models.quote import SupplierQuote
from app.models.rfq import Rfq
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.rules.supplier_score import ScoreInputs
from app.services.supplier_score import supplier_score_history
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    token = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Supplier score {label} {token}",
        auth_org_id=f"supplier-score-{label}-{token}",
        slug=f"supplier-score-{label}-{token}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


async def _suppliers(db: AsyncSession, tenant_id: UUID) -> tuple[Supplier, Supplier]:
    first = Supplier.new(
        tenant_id=tenant_id,
        name="Scored Supplier",
        normalized_name="scored supplier",
        do_not_cite=False,
    )
    second = Supplier.new(
        tenant_id=tenant_id,
        name="Unchanged Supplier",
        normalized_name="unchanged supplier",
        do_not_cite=True,
    )
    second.score = Decimal("100")
    async with with_tenant(db, tenant_id):
        db.add_all((first, second))
        await db.flush()
    return first, second


@pytest.mark.asyncio
async def test_job_updates_score_and_history_only_on_change(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = await _tenant(db, "change")
    first, second = await _suppliers(db, tenant.id)

    async def _inputs(session: AsyncSession, supplier_id: UUID) -> ScoreInputs:
        del session, supplier_id
        return ScoreInputs(
            price_ratio=Decimal("1"),
            mismatch_rate=Decimal("0"),
            response_days=Decimal("1"),
            open_contract_breaches=Decimal("0"),
        )

    monkeypatch.setattr("app.jobs.supplier_score.gather_inputs", _inputs)

    async with with_tenant(db, tenant.id):
        await supplier_score(db, {})

    async with with_tenant(db, tenant.id):
        history = list(
            (
                await db.execute(
                    select(supplier_score_history).where(
                        supplier_score_history.c.supplier_id == first.id
                    )
                )
            ).mappings()
        )
        audits = list(
            (
                await db.scalars(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tenant.id,
                        AuditLog.action == "supplier.scored",
                    )
                )
            ).all()
        )
    assert first.score == Decimal("100.00")
    assert second.score == Decimal("100.00")
    assert len(history) == 1
    assert history[0]["score"] == Decimal("100.00")
    assert len(audits) == 1

    async with with_tenant(db, tenant.id):
        await supplier_score(db, {})

    async with with_tenant(db, tenant.id):
        assert (
            len(
                list(
                    (
                        await db.execute(
                            select(supplier_score_history).where(
                                supplier_score_history.c.supplier_id == first.id
                            )
                        )
                    ).mappings()
                )
            )
            == 1
        )
        assert (
            len(
                list(
                    (
                        await db.scalars(
                            select(AuditLog).where(
                                AuditLog.tenant_id == tenant.id,
                                AuditLog.action == "supplier.scored",
                            )
                        )
                    ).all()
                )
            )
            == 1
        )


async def _score_band_supplier(  # noqa: PLR0913 -- one argument per differentiating input
    db: AsyncSession,
    tenant: Tenant,
    canonical: CanonicalItem,
    *,
    name: str,
    price: Decimal,
    invoice_price: Decimal,
    response_days: int,
) -> Supplier:
    """Persist one supplier plus the price/invoice/quote evidence gather_inputs() reads."""

    supplier = Supplier.new(tenant_id=tenant.id, name=name, normalized_name=name.casefold())
    db.add(supplier)
    await db.flush()

    catalog_item = CatalogItem.new(
        tenant_id=tenant.id,
        supplier_id=supplier.id,
        supplier_sku=f"{name}-1",
        description=f"{name} gloves box",
        canonical_item_id=canonical.id,
    )
    observation = PriceObservation.new(
        tenant_id=tenant.id,
        canonical_item_id=canonical.id,
        supplier_id=supplier.id,
        source_type=SourceType.QUOTE,
        source_id=uuid4(),
        observed_at=datetime(2026, 8, 1, tzinfo=UTC),
        quoted_price=price,
        quoted_unit="each",
        currency="USD",
    )
    observation.normalization_status = NormalizationStatus.NORMALIZED.value
    observation.normalized_unit_price = price

    po = PurchaseOrder.new(
        tenant_id=tenant.id,
        supplier_id=supplier.id,
        po_number=f"PO-{name}-1",
        ordered_at=date(2026, 7, 1),
        currency="USD",
        source_hash=f"{name}-po-hash",
    )
    invoice = Invoice.new(
        tenant_id=tenant.id,
        supplier_id=supplier.id,
        invoice_number=f"INV-{name}-1",
        issued_at=date(2026, 7, 15),
        currency="USD",
    )
    rfq = Rfq.new(tenant_id=tenant.id, title=f"Gloves RFQ {name}")
    rfq.sent_at = datetime(2026, 6, 1, tzinfo=UTC)

    db.add_all((catalog_item, observation, po, invoice, rfq))
    await db.flush()

    db.add_all(
        (
            PurchaseOrderLine.new(
                tenant_id=tenant.id,
                purchase_order_id=po.id,
                line_no=1,
                catalog_item_id=catalog_item.id,
                description=f"{name} gloves box",
                quantity=Decimal("10"),
                unit="each",
                unit_price=price,
            ),
            InvoiceLine.new(
                tenant_id=tenant.id,
                invoice_id=invoice.id,
                line_no=1,
                catalog_item_id=catalog_item.id,
                description=f"{name} gloves box",
                quantity=Decimal("10"),
                unit="each",
                unit_price=invoice_price,
                line_type=LineType.GOODS,
            ),
            SupplierQuote.new(
                tenant_id=tenant.id,
                supplier_id=supplier.id,
                quoted_at=date(2026, 6, 1) + timedelta(days=response_days),
                currency="USD",
                rfq_id=rfq.id,
            ),
        )
    )
    return supplier


@pytest.mark.asyncio
async def test_seed_scores_within_expected_bands(db: AsyncSession) -> None:
    """Nordic (clean pricing, accurate invoices, fast quotes) must outscore
    Delta (expensive, mismatched invoices, slow quotes) through the real
    gather_inputs() SQL, not a mocked ScoreInputs. This builds a dedicated
    fixture rather than reusing the shared Harbor Fresh Foods seed: that seed
    does not yet carry price/invoice/quote history for its Nordic and Delta
    rows under the four v1 components, so it cannot itself produce a
    real band difference without changes that risk regressing every other
    test and e2e spec pinned to the seed's current numbers.
    """

    tenant = await _tenant(db, "seed-bands")
    async with with_tenant(db, tenant.id):
        canonical = CanonicalItem.new(tenant_id=tenant.id, name="Nitrile gloves", base_unit="each")
        db.add(canonical)
        await db.flush()

        await _score_band_supplier(
            db,
            tenant,
            canonical,
            name="Nordic Labels AB",
            price=Decimal("8.00"),
            invoice_price=Decimal("8.00"),
            response_days=1,
        )
        await _score_band_supplier(
            db,
            tenant,
            canonical,
            name="Delta Gloves GmbH",
            price=Decimal("12.00"),
            invoice_price=Decimal("15.00"),
            response_days=14,
        )

        await db.flush()
        await supplier_score(db, {})
        rows = list((await db.scalars(select(Supplier))).all())

    scores = {row.name: row.score for row in rows}
    assert scores["Nordic Labels AB"] is not None
    assert scores["Delta Gloves GmbH"] is not None
    assert scores["Nordic Labels AB"] > scores["Delta Gloves GmbH"]


COVERS: list[str] = []
