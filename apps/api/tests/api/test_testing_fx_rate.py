"""``PUT``/``DELETE /testing/fx-rate`` renormalize every currency an ECB rate can affect.

Everything here runs inside the ``db`` fixture's per-test savepoint, including the
endpoint functions' own ``session.commit()`` calls (a savepoint release, not a real
commit -- see ``tests/conftest.py``'s ``join_transaction_mode="create_savepoint"``), so
nothing escapes to the real database and a hardcoded ``harbor-fresh`` slug never
collides with a parallel xdist worker's own tenant.
"""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from app.db.tenant import with_tenant
from app.jobs.normalize import normalize_observations
from app.models.item import CanonicalItem
from app.models.quote import QuoteLine, QuoteStatus, SupplierQuote
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.routers.testing import FxRateWrite, delete_fx_rate, put_fx_rate
from sqlalchemy.ext.asyncio import AsyncSession


async def _harbor_fresh_eur_line(db: AsyncSession) -> tuple[Tenant, QuoteLine]:
    """A tenant slugged ``harbor-fresh`` (the endpoint's hardcoded lookup) with one
    EUR-denominated quote line against a USD base currency -- the exact shape of the
    seeded Delta Gloves quote this endpoint exists for.
    """

    tenant = Tenant.new(
        "Harbor Fresh Foods", f"seed-harbor-fresh-{uuid4().hex[:8]}", "harbor-fresh"
    )
    db.add(tenant)
    await db.commit()
    async with with_tenant(db, tenant.id):
        db.add(TenantSettings.new(tenant.id))  # base_currency defaults to USD
        item = CanonicalItem.new(
            tenant_id=tenant.id, name="Nitrile gloves, medium", base_unit="each"
        )
        supplier = Supplier.new(
            tenant_id=tenant.id, name="Delta Gloves GmbH", normalized_name="delta-gloves-gmbh"
        )
        db.add_all([item, supplier])
        await db.flush()
        quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            quoted_at=date(2026, 9, 5),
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
            quoted_price=Decimal("42.50"),
            quoted_unit="each",
            currency="EUR",
            tax_included=False,
            effective_date=date(2026, 9, 5),
        )
        db.add(line)
        await db.flush()
    return tenant, line


@pytest.mark.asyncio
async def test_put_fx_rate_renormalizes_a_eur_line_against_a_usd_base(db: AsyncSession) -> None:
    """The bug this guards: a ``quote="USD"`` rate must also trigger EUR-currency lines
    converting to a USD base, not only lines whose own currency is USD.
    """

    tenant, line = await _harbor_fresh_eur_line(db)

    await put_fx_rate(
        FxRateWrite(rate_date=date(2026, 9, 4), quote="USD", rate=Decimal("1.09")), db
    )

    async with with_tenant(db, tenant.id):
        await normalize_observations(db, {"currency": "EUR"})
        await normalize_observations(db, {"currency": "USD"})
        await db.refresh(line)

    assert line.normalization_status == "normalized", line.unresolved_reasons
    assert line.fx_rate == Decimal("1.090000")
    assert line.fx_rate_date == date(2026, 9, 4)


@pytest.mark.asyncio
async def test_delete_fx_rate_renormalizes_the_line_back_to_unresolved(db: AsyncSession) -> None:
    tenant, line = await _harbor_fresh_eur_line(db)

    await put_fx_rate(
        FxRateWrite(rate_date=date(2026, 9, 4), quote="USD", rate=Decimal("1.09")), db
    )
    async with with_tenant(db, tenant.id):
        await normalize_observations(db, {"currency": "EUR"})
        await db.refresh(line)
    assert line.fx_rate is not None

    await delete_fx_rate(date(2026, 9, 4), "USD", db)
    async with with_tenant(db, tenant.id):
        await normalize_observations(db, {"currency": "EUR"})
        await db.refresh(line)

    # A transient FX outage keeps the last good price and fx_rate rather than
    # destroying them (app/services/normalization.py's stale branch) -- it
    # flags ``stale`` and records the reason, but does not null anything out.
    assert line.normalization_status == "normalized"
    assert line.stale is True
    assert line.unresolved_reasons == ["fx_unavailable"]
    assert line.fx_rate == Decimal("1.090000")


# Both endpoints are ``include_in_schema=False`` (test-only, e2e infra), so there is
# no OpenAPI operation for this file's COVERS list to name.
COVERS: list[str] = []
