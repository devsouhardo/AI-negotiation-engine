"""Compare API wired to the real rules-based baseline (issue #236)."""

from collections.abc import AsyncIterator, Callable
from datetime import date
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.engine import _async_database_url
from app.db.tenant import with_tenant
from app.models.fx import FxRate
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem
from app.models.negotiation_policy import NegotiationPolicy
from app.models.price_observation import PriceObservation, SourceType
from app.models.quote import QuoteLine, SupplierQuote
from app.models.rfq import Rfq
from app.models.supplier import Supplier, SupplierContact
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.seed.harbor_fresh import _reset_seeded, seed_tenant
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

GLOVE_ITEM_NAME = "Nitrile gloves, medium"
RFQ_TITLE = "RFQ-2031 Nitrile gloves, medium"
_EUR_USD_RATE_DATE = date(2026, 9, 4)


@pytest.fixture
async def seeded_tenant(
    engine: AsyncEngine, settings: Settings
) -> AsyncIterator[tuple[AsyncSession, Tenant]]:
    """A freshly seeded Harbor Fresh Foods tenant, committed for real.

    Mirrors ``tests/api/test_compare_api.py``'s fixture of the same name.
    """

    migrate_url = str(settings.DATABASE_URL_TEST_MIGRATE or settings.DATABASE_URL_TEST)
    migrate_engine = create_async_engine(_async_database_url(migrate_url), poolclass=NullPool)
    slug = f"compare-baseline-{uuid4().hex[:12]}"
    try:
        async with AsyncSession(migrate_engine, expire_on_commit=False) as session:
            existing_rate = await session.scalar(
                select(FxRate).where(FxRate.rate_date == _EUR_USD_RATE_DATE, FxRate.quote == "USD")
            )
            inserted_rate = existing_rate is None
            if inserted_rate:
                session.add(FxRate(rate_date=_EUR_USD_RATE_DATE, quote="USD", rate=Decimal("1.09")))
                await session.commit()

            result = await seed_tenant(slug, session=session)
            tenant = result.tenant
            try:
                yield session, tenant
            finally:
                if inserted_rate:
                    await session.execute(
                        delete(FxRate).where(
                            FxRate.rate_date == _EUR_USD_RATE_DATE, FxRate.quote == "USD"
                        )
                    )
                    await session.commit()
                async with with_tenant(session, tenant.id):
                    await session.execute(delete(QuoteLine).where(QuoteLine.tenant_id == tenant.id))
                    await session.execute(
                        delete(SupplierQuote).where(SupplierQuote.tenant_id == tenant.id)
                    )
                    await _reset_seeded(session, tenant.id)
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


def _headers(tenant: Tenant, auth_headers: Callable[..., dict[str, str]]) -> dict[str, str]:
    return auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)


async def _rfq_id(session: AsyncSession, tenant_id: UUID) -> UUID:
    async with with_tenant(session, tenant_id):
        rfq = await session.scalar(
            select(Rfq).where(Rfq.tenant_id == tenant_id, Rfq.title == RFQ_TITLE)
        )
    assert rfq is not None
    return rfq.id


async def _inv_8812_observation_id(session: AsyncSession, tenant_id: UUID) -> UUID:
    async with with_tenant(session, tenant_id):
        observation_id = await session.scalar(
            select(PriceObservation.id)
            .join(InvoiceLine, InvoiceLine.id == PriceObservation.source_id)
            .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
            .where(
                PriceObservation.tenant_id == tenant_id,
                PriceObservation.source_type == SourceType.INVOICE.value,
                Invoice.invoice_number == "INV-8812",
            )
        )
    assert observation_id is not None
    return observation_id


@pytest.mark.asyncio
async def test_compare_rfq_2031_baseline_from_rules(
    client: httpx.AsyncClient,
    seeded_tenant: tuple[AsyncSession, Tenant],
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """The gloves baseline is the rules-selected latest paid invoice, INV-8812 at 0.520."""

    session, tenant = seeded_tenant
    rfq_id = await _rfq_id(session, tenant.id)
    expected_observation_id = await _inv_8812_observation_id(session, tenant.id)

    response = await client.get(
        "/compare", params={"rfq_id": str(rfq_id)}, headers=_headers(tenant, auth_headers)
    )

    assert response.status_code == 200
    baseline = cast("dict[str, object]", response.json()["baseline"])
    assert Decimal(str(baseline["price"])) == Decimal("0.520")
    assert baseline["source_type"] == "invoice"
    assert UUID(str(baseline["observation_id"])) == expected_observation_id


@pytest.mark.asyncio
async def test_compare_item_without_history_reports_no_baseline(
    client: httpx.AsyncClient,
    seeded_tenant: tuple[AsyncSession, Tenant],
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """A canonical item with no price observations refuses to compare, not guesses."""

    session, tenant = seeded_tenant
    async with with_tenant(session, tenant.id):
        item = CanonicalItem.new(tenant_id=tenant.id, name="Untested widget", base_unit="each")
        session.add(item)
        await session.flush()
        item_id = item.id
        await session.commit()

    try:
        response = await client.get(
            "/compare",
            params={"canonical_item_id": str(item_id)},
            headers=_headers(tenant, auth_headers),
        )

        assert response.status_code == 200
        body = response.json()
        assert body["baseline"] is None
        assert body["baseline_reason"] == "no_normalized_observation"
        assert body["best"] is None
    finally:
        async with with_tenant(session, tenant.id):
            await session.execute(delete(CanonicalItem).where(CanonicalItem.id == item_id))
            await session.commit()


COVERS = [
    "GET /compare",
]
