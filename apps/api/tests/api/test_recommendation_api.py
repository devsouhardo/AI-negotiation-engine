"""Item supplier recommendation API tests (issue #267)."""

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
from app.jobs.scan_opportunities import scan_opportunities
from app.jobs.supplier_score import supplier_score
from app.models.fx import FxRate
from app.models.item import CanonicalItem, ItemPack
from app.models.negotiation_policy import NegotiationPolicy
from app.models.quote import QuoteLine, SupplierQuote
from app.models.recommendation import Recommendation
from app.models.supplier import Supplier, SupplierContact
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.seed.harbor_fresh import _reset_seeded, seed_tenant
from app.services.normalization import fx_for_session, normalize_row
from app.services.supplier_score import supplier_score_history
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

GLOVE_ITEM_NAME = "Nitrile gloves, medium"
_EUR_USD_RATE_DATE = date(2026, 9, 4)
_V2_COMPONENTS = {
    "price",
    "accuracy",
    "responsiveness",
    "compliance",
    "reliability",
    "quote_discipline",
}


@pytest.fixture
async def seeded_tenant(
    engine: AsyncEngine, settings: Settings
) -> AsyncIterator[tuple[AsyncSession, Tenant]]:
    """A freshly seeded Harbor Fresh Foods tenant (see ``test_compare_api.py``)."""

    migrate_url = str(settings.DATABASE_URL_TEST_MIGRATE or settings.DATABASE_URL_TEST)
    migrate_engine = create_async_engine(_async_database_url(migrate_url), poolclass=NullPool)
    slug = f"recommend-{uuid4().hex[:12]}"
    try:
        async with AsyncSession(migrate_engine, expire_on_commit=False) as session:
            existing_rate = await session.scalar(
                select(FxRate).where(FxRate.rate_date == _EUR_USD_RATE_DATE, FxRate.quote == "USD")
            )
            inserted_rate = existing_rate is None
            if inserted_rate:
                session.add(FxRate(rate_date=_EUR_USD_RATE_DATE, quote="USD", rate=Decimal("1.09")))
            # seed_tenant needs a session with no open transaction, which the
            # lookup above begins even when the rate already exists.
            await session.commit()

            tenant = (await seed_tenant(slug, session=session)).tenant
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
                    await session.execute(
                        delete(Recommendation).where(Recommendation.tenant_id == tenant.id)
                    )
                    await session.execute(
                        delete(supplier_score_history).where(
                            supplier_score_history.c.tenant_id == tenant.id
                        )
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


async def _glove_item(session: AsyncSession, tenant_id: UUID) -> CanonicalItem:
    item = await session.scalar(
        select(CanonicalItem).where(
            CanonicalItem.tenant_id == tenant_id, CanonicalItem.name == GLOVE_ITEM_NAME
        )
    )
    assert item is not None
    return item


async def _confirm_case_pack(session: AsyncSession, tenant_id: UUID) -> UUID:
    """Confirm Crestline's case of 10 and renormalize its quote (as #233's test does)."""

    async with with_tenant(session, tenant_id):
        item = await _glove_item(session, tenant_id)
        case_pack = await session.scalar(
            select(ItemPack).where(
                ItemPack.tenant_id == tenant_id,
                ItemPack.canonical_item_id == item.id,
                ItemPack.pack_name == "case",
            )
        )
        assert case_pack is not None
        case_pack.confirmed = True
        await session.flush()
        crestline_line = await session.scalar(
            select(QuoteLine)
            .join(SupplierQuote, SupplierQuote.id == QuoteLine.supplier_quote_id)
            .where(
                QuoteLine.tenant_id == tenant_id,
                SupplierQuote.reference == "SQ-2031-C",
                QuoteLine.line_no == 1,
            )
        )
        assert crestline_line is not None
        await normalize_row(session, crestline_line, await fx_for_session(session, "USD"), "USD")
        await session.commit()
        return item.id


def _supplier_name(node: object) -> str:
    return cast("str", cast("dict[str, object]", node)["name"])


def _reasons(body: dict[str, object]) -> dict[str, str]:
    """Supplier name to reason code, for the per-supplier reasons."""

    return {
        _supplier_name(reason["supplier"]): cast("str", reason["code"])
        for reason in cast("list[dict[str, object]]", body["reasons"])
    }


# ``seeded_tenant`` comes first in each signature so it is torn down last: the
# client's test transaction holds locks on seeded rows (its recommendation row
# references them) until that transaction rolls back.
@pytest.mark.gate
@pytest.mark.asyncio
async def test_seed_gloves_recommends_crestline_after_pack_confirm_else_meridian(
    seeded_tenant: tuple[AsyncSession, Tenant],
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    session, tenant = seeded_tenant
    async with with_tenant(session, tenant.id):
        item_id = (await _glove_item(session, tenant.id)).id
    url = f"/items/{item_id}/recommendation"

    before = await client.get(url, headers=_headers(tenant, auth_headers))

    assert before.status_code == 200
    body = before.json()
    assert body["status"] == "recommended"
    assert _supplier_name(body["supplier"]) == "Meridian Supplies"
    assert Decimal(str(body["landed_unit_price"])) == Decimal("0.488333")
    reasons = _reasons(body)
    assert reasons["Meridian Supplies"] == "lowest_landed"
    # Pack unresolved and tier incompatible: never ranked, always explained.
    assert reasons["Crestline Distribution"] == "excluded_unverified"
    assert reasons["Delta Gloves GmbH"] == "excluded_unverified"
    candidates = cast("list[dict[str, object]]", body["candidates"])
    apex = next(c for c in candidates if _supplier_name(c["supplier"]) == "Apex Packaging Co")
    assert apex["incumbent"] is True
    assert Decimal(str(apex["landed_unit_price"])) == Decimal("0.520")
    assert cast("dict[str, object]", apex["evidence"])["source_type"] == "price_observation"
    assert [_supplier_name(alt["supplier"]) for alt in body["alternatives"]] == [
        "Apex Packaging Co"
    ]
    # Unchanged inputs: the stored row is reused, not recomputed.
    again = (await client.get(url, headers=_headers(tenant, auth_headers))).json()
    assert again["inputs_hash"] == body["inputs_hash"]
    assert again["computed_at"] == body["computed_at"]

    await _confirm_case_pack(session, tenant.id)
    # The scan job runs on the client's own session: the recommendation row
    # written by the GET above lives in that (rolled-back) test transaction.
    async with with_tenant(db, tenant.id):
        await scan_opportunities(db, {"canonical_item_id": str(item_id)})
        stored = await db.scalar(
            select(Recommendation).where(Recommendation.canonical_item_id == item_id)
        )
        assert stored is not None
        crestline = await db.scalar(
            select(Supplier).where(
                Supplier.tenant_id == tenant.id, Supplier.name == "Crestline Distribution"
            )
        )
        assert crestline is not None
        assert stored.supplier_id == crestline.id
        stored_hash = stored.inputs_hash

    after = await client.get(url, headers=_headers(tenant, auth_headers))

    assert after.status_code == 200
    body = after.json()
    assert _supplier_name(body["supplier"]) == "Crestline Distribution"
    assert Decimal(str(body["landed_unit_price"])) == Decimal("0.470")
    assert _reasons(body)["Crestline Distribution"] == "lowest_landed"
    assert body["inputs_hash"] == stored_hash
    assert [_supplier_name(alt["supplier"]) for alt in body["alternatives"]] == [
        "Meridian Supplies",
        "Apex Packaging Co",
    ]


@pytest.mark.asyncio
async def test_score_v2_components_present(
    seeded_tenant: tuple[AsyncSession, Tenant],
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    _, tenant = seeded_tenant
    # The app-role session the client shares, so RLS scopes the job to this tenant.
    async with with_tenant(db, tenant.id):
        await supplier_score(db, {})
        item_id = (await _glove_item(db, tenant.id)).id
        history = list(
            (
                await db.execute(
                    select(supplier_score_history.c.components).where(
                        supplier_score_history.c.tenant_id == tenant.id
                    )
                )
            ).scalars()
        )

    assert history
    assert all(set(components) == _V2_COMPONENTS for components in history)

    response = await client.get(
        f"/items/{item_id}/recommendation", headers=_headers(tenant, auth_headers)
    )

    assert response.status_code == 200
    candidates = cast("list[dict[str, object]]", response.json()["candidates"])
    scored = [c for c in candidates if c["score_components"]]
    assert scored
    for candidate in scored:
        assert set(cast("dict[str, object]", candidate["score_components"])) == _V2_COMPONENTS


COVERS = [
    "GET /items/{item_id}/recommendation",
]
