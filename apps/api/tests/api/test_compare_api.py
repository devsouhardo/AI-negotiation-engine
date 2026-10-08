"""Quote comparison API tests: per RFQ and per canonical item (issue #233)."""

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
from app.models.item import CanonicalItem, ItemPack
from app.models.negotiation_policy import NegotiationPolicy
from app.models.quote import QuoteLine, QuoteStatus, SupplierQuote
from app.models.rfq import Rfq
from app.models.supplier import Supplier, SupplierContact
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.seed.harbor_fresh import _reset_seeded, seed_tenant
from app.services.normalization import fx_for_session, normalize_row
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

    Mirrors ``tests/api/test_seed.py``'s fixture: ``seed_tenant`` commits
    through the migrate role because it is administrative tooling, not a
    request path, so this runs through a dedicated migrate-role session and
    cleans up everything it committed.
    """

    migrate_url = str(settings.DATABASE_URL_TEST_MIGRATE or settings.DATABASE_URL_TEST)
    migrate_engine = create_async_engine(_async_database_url(migrate_url), poolclass=NullPool)
    slug = f"compare-{uuid4().hex[:12]}"
    try:
        async with AsyncSession(migrate_engine, expire_on_commit=False) as session:
            # The Delta Gloves quote (RFQ-2031) is EUR and needs a EUR/USD
            # rate to normalize during seeding. FxRate is global, permanent
            # reference data shared by the whole test session (see
            # harbor_fresh.FX_RATES), so this rate is inserted and removed
            # here rather than added to that shared fixture.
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
                    # A test may add its own quote rows on the seeded RFQ line
                    # (e.g. the pending-normalization case), which
                    # _reset_seeded's stable-key deletes don't know about and
                    # which would block its own rfq_line delete with a
                    # foreign key violation; sweep those first.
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


async def _canonical_item_id(session: AsyncSession, tenant_id: UUID) -> UUID:
    async with with_tenant(session, tenant_id):
        item = await session.scalar(
            select(CanonicalItem).where(
                CanonicalItem.tenant_id == tenant_id, CanonicalItem.name == GLOVE_ITEM_NAME
            )
        )
    assert item is not None
    return item.id


def _row_by_supplier(rows: list[dict[str, object]], name: str) -> dict[str, object]:
    for row in rows:
        supplier = cast("dict[str, object]", row["supplier"])
        if supplier["name"] == name:
            return row
    raise AssertionError(f"no row for supplier {name!r}")


def _landed(row: dict[str, object]) -> Decimal:
    normalized = cast("dict[str, object]", row["normalized"])
    return Decimal(str(normalized["landed_unit_price"]))


@pytest.mark.asyncio
async def test_seed_rfq_2031_rows_match_mock(
    client: httpx.AsyncClient,
    seeded_tenant: tuple[AsyncSession, Tenant],
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    session, tenant = seeded_tenant
    rfq_id = await _rfq_id(session, tenant.id)

    response = await client.get(
        "/compare", params={"rfq_id": str(rfq_id)}, headers=_headers(tenant, auth_headers)
    )

    assert response.status_code == 200
    body = response.json()
    rows = cast("list[dict[str, object]]", body["rows"])

    apex = _row_by_supplier(rows, "Apex Packaging Co")
    assert apex["status"] == "comparable"
    assert _landed(apex) == Decimal("0.480")

    meridian = _row_by_supplier(rows, "Meridian Supplies")
    assert meridian["status"] == "comparable"
    assert _landed(meridian) == Decimal("0.488")  # the price scale (#620)
    assert Decimal(str(meridian["delta_pct"])) == Decimal("-6.1")  # -6.09 at full precision

    crestline = _row_by_supplier(rows, "Crestline Distribution")
    assert crestline["status"] == "blocked"
    assert crestline["blocked_reasons"] == ["pack_unresolved"]

    delta = _row_by_supplier(rows, "Delta Gloves GmbH")
    assert delta["status"] == "blocked"
    assert delta["blocked_reasons"] == ["tier_incompatible"]
    delta_normalized = cast("dict[str, object]", delta["normalized"])
    assert Decimal(str(delta_normalized["fx_rate"])) == Decimal("1.090000")
    assert delta_normalized["fx_rate_date"] == "2026-09-04"

    best = cast("dict[str, object]", body["best"])
    assert cast("dict[str, object]", best["supplier"])["name"] == "Meridian Supplies"
    assert Decimal(str(best["delta_pct"])) == Decimal("-6.1")
    # Full precision, rounded once: the same figure OPP-201 shows (#632).
    assert Decimal(str(body["savings_per_year"])) == Decimal("3800.04")


@pytest.mark.gate
@pytest.mark.asyncio
async def test_naive_numbers_show_trap(
    client: httpx.AsyncClient,
    seeded_tenant: tuple[AsyncSession, Tenant],
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    session, tenant = seeded_tenant
    rfq_id = await _rfq_id(session, tenant.id)

    response = await client.get(
        "/compare", params={"rfq_id": str(rfq_id)}, headers=_headers(tenant, auth_headers)
    )

    assert response.status_code == 200
    rows = cast("list[dict[str, object]]", response.json()["rows"])

    apex = _row_by_supplier(rows, "Apex Packaging Co")
    assert Decimal(str(apex["naive_number"])) == Decimal("48.00")
    assert _landed(apex) == Decimal("0.480")

    meridian = _row_by_supplier(rows, "Meridian Supplies")
    assert Decimal(str(meridian["naive_number"])) == Decimal("0.55")
    # Raw view against INV-8812's 52.00 per box (#624): (52.00 - 0.55) x 1,000.
    assert Decimal(str(meridian["naive_saving"])) == Decimal("51450")
    # The trap ratio (#640): 52.00 / 0.55 = 94.5, half-up to a whole number.
    assert Decimal(str(meridian["naive_ratio"])) == Decimal("95")
    assert Decimal(str(apex["naive_ratio"])) == Decimal("1")
    assert _landed(meridian) == Decimal("0.488")


@pytest.mark.asyncio
async def test_row_returns_ex_tax_and_freight(
    client: httpx.AsyncClient,
    seeded_tenant: tuple[AsyncSession, Tenant],
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """The landed price's breakdown is returned, not "not available" (#639)."""

    session, tenant = seeded_tenant
    rfq_id = await _rfq_id(session, tenant.id)

    response = await client.get(
        "/compare", params={"rfq_id": str(rfq_id)}, headers=_headers(tenant, auth_headers)
    )

    assert response.status_code == 200
    rows = cast("list[dict[str, object]]", response.json()["rows"])

    # Meridian quotes 0.55 incl 20% tax plus 30 freight per 1,000: 0.458 ex tax, +0.030.
    meridian = cast("dict[str, object]", _row_by_supplier(rows, "Meridian Supplies")["normalized"])
    assert Decimal(str(meridian["unit_price_ex_tax"])) == Decimal("0.458")
    assert Decimal(str(meridian["freight_per_unit"])) == Decimal("0.030")
    assert Decimal(str(meridian["discount_per_unit"])) == Decimal("0")
    assert (
        Decimal(str(meridian["unit_price_ex_tax"]))
        + Decimal(str(meridian["freight_per_unit"]))
        - Decimal(str(meridian["discount_per_unit"]))
    ) == Decimal(str(meridian["landed_unit_price"]))

    # A blocked row has no stored breakdown to show.
    crestline = _row_by_supplier(rows, "Crestline Distribution")
    assert crestline["normalized"] is None


@pytest.mark.asyncio
async def test_after_pack_confirm_crestline_best_at_0_470(
    client: httpx.AsyncClient,
    seeded_tenant: tuple[AsyncSession, Tenant],
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    session, tenant = seeded_tenant
    rfq_id = await _rfq_id(session, tenant.id)

    async with with_tenant(session, tenant.id):
        item = await session.scalar(
            select(CanonicalItem).where(
                CanonicalItem.tenant_id == tenant.id, CanonicalItem.name == GLOVE_ITEM_NAME
            )
        )
        assert item is not None
        case_pack = await session.scalar(
            select(ItemPack).where(
                ItemPack.tenant_id == tenant.id,
                ItemPack.canonical_item_id == item.id,
                ItemPack.pack_name == "case",
            )
        )
        assert case_pack is not None
        case_pack.confirmed = True
        await session.flush()

        crestline_quote = await session.scalar(
            select(SupplierQuote).where(
                SupplierQuote.tenant_id == tenant.id, SupplierQuote.reference == "SQ-2031-C"
            )
        )
        assert crestline_quote is not None
        crestline_line = await session.scalar(
            select(QuoteLine).where(
                QuoteLine.tenant_id == tenant.id,
                QuoteLine.supplier_quote_id == crestline_quote.id,
                QuoteLine.line_no == 1,
            )
        )
        assert crestline_line is not None
        fx = await fx_for_session(session, "USD")
        await normalize_row(session, crestline_line, fx, "USD")
        await session.commit()

    response = await client.get(
        "/compare", params={"rfq_id": str(rfq_id)}, headers=_headers(tenant, auth_headers)
    )

    assert response.status_code == 200
    body = response.json()
    rows = cast("list[dict[str, object]]", body["rows"])
    crestline = _row_by_supplier(rows, "Crestline Distribution")
    assert crestline["status"] == "comparable"
    assert _landed(crestline) == Decimal("0.470")

    best = cast("dict[str, object]", body["best"])
    assert cast("dict[str, object]", best["supplier"])["name"] == "Crestline Distribution"


@pytest.mark.asyncio
async def test_inputs_table_marks_unresolved_cells(
    client: httpx.AsyncClient,
    seeded_tenant: tuple[AsyncSession, Tenant],
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    session, tenant = seeded_tenant
    rfq_id = await _rfq_id(session, tenant.id)

    response = await client.get(
        "/compare", params={"rfq_id": str(rfq_id)}, headers=_headers(tenant, auth_headers)
    )

    assert response.status_code == 200
    inputs = cast("list[dict[str, object]]", response.json()["inputs"])
    by_label = {
        cast("str", row["label"]): cast("dict[str, object]", row["cells"]) for row in inputs
    }

    pack_cells = by_label["unit / pack"]
    assert cast("dict[str, object]", pack_cells["Crestline Distribution"])["resolved"] is False
    assert cast("dict[str, object]", pack_cells["Apex Packaging Co"])["resolved"] is True

    tier_cells = by_label["quantity tier"]
    assert cast("dict[str, object]", tier_cells["Delta Gloves GmbH"])["resolved"] is False
    assert cast("dict[str, object]", tier_cells["Meridian Supplies"])["resolved"] is True

    fx_cells = by_label["currency / FX"]
    delta_fx = cast("dict[str, object]", fx_cells["Delta Gloves GmbH"])
    assert delta_fx["value"] == "EUR @1.09 ECB 09-04"
    assert cast("dict[str, object]", fx_cells["Apex Packaging Co"])["value"] == "USD"

    # The site row names the site, never its id (#621).
    site_values = [cast("dict[str, object]", cell)["value"] for cell in by_label["site"].values()]
    assert not any(isinstance(value, str) and len(value) == 36 for value in site_values)


@pytest.mark.asyncio
async def test_pending_normalization_shown_as_pending(
    client: httpx.AsyncClient,
    seeded_tenant: tuple[AsyncSession, Tenant],
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    session, tenant = seeded_tenant
    rfq_id = await _rfq_id(session, tenant.id)

    async with with_tenant(session, tenant.id):
        item = await session.scalar(
            select(CanonicalItem).where(
                CanonicalItem.tenant_id == tenant.id, CanonicalItem.name == GLOVE_ITEM_NAME
            )
        )
        assert item is not None
        nordic = await session.scalar(
            select(Supplier).where(
                Supplier.tenant_id == tenant.id, Supplier.name == "Nordic Labels AB"
            )
        )
        assert nordic is not None
        rfq = await session.scalar(
            select(Rfq).where(Rfq.tenant_id == tenant.id, Rfq.title == RFQ_TITLE)
        )
        assert rfq is not None
        rfq_line = rfq.lines[0]

        pending_quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=nordic.id,
            rfq_id=rfq.id,
            quoted_at=rfq.sent_at.date() if rfq.sent_at else rfq.created_at.date(),
            currency="USD",
            reference="SQ-2031-E",
            status=QuoteStatus.EXTRACTED,
        )
        session.add(pending_quote)
        await session.flush()
        pending_line = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=pending_quote.id,
            rfq_line_id=rfq_line.id,
            line_no=1,
            supplier_description=item.name,
            canonical_item_id=item.id,
            quoted_price=Decimal("0.50"),
            quoted_unit="each",
            currency="USD",
        )
        session.add(pending_line)
        await session.commit()

    response = await client.get(
        "/compare", params={"rfq_id": str(rfq_id)}, headers=_headers(tenant, auth_headers)
    )

    assert response.status_code == 200
    rows = cast("list[dict[str, object]]", response.json()["rows"])
    nordic_row = _row_by_supplier(rows, "Nordic Labels AB")
    assert nordic_row["status"] == "pending"
    assert nordic_row["normalized"] is None
    assert nordic_row["blocked_reasons"] == []


@pytest.mark.asyncio
async def test_404_and_422(
    client: httpx.AsyncClient,
    seeded_tenant: tuple[AsyncSession, Tenant],
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    _, tenant = seeded_tenant
    headers = _headers(tenant, auth_headers)

    missing_rfq = await client.get("/compare", params={"rfq_id": str(uuid4())}, headers=headers)
    assert missing_rfq.status_code == 404
    assert missing_rfq.json()["type"] == "not_found"

    missing_item = await client.get(
        "/compare", params={"canonical_item_id": str(uuid4())}, headers=headers
    )
    assert missing_item.status_code == 404
    assert missing_item.json()["type"] == "not_found"

    neither = await client.get("/compare", headers=headers)
    assert neither.status_code == 422
    assert neither.json()["type"] == "validation_error"


COVERS = [
    "GET /compare",
]
