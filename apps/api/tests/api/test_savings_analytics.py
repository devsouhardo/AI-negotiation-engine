"""Savings funnel analytics API tests."""

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.approval import Approval, ApprovalStatus
from app.models.item import CanonicalItem
from app.models.negotiation import RiskTier
from app.models.opportunity import Opportunity, OpportunityKind
from app.models.price_observation import PriceObservation, SourceType
from app.models.quote import QuoteLine, SupplierQuote
from app.models.savings import SavingsEvent, SavingsStage
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.models.tenant_settings import TenantSettings
from app.schemas.savings import SavingsEventRead, SavingsSummary
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture(autouse=True)
async def _close_request_transaction(db: AsyncSession) -> AsyncIterator[None]:
    """Close the committed helper/request session before schema teardown."""

    yield
    await db.rollback()


async def _tenant(db: AsyncSession, label: str) -> tuple[Tenant, Supplier, CanonicalItem, UUID]:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(
        name=f"Savings {label} {suffix}",
        auth_org_id=f"org-savings-{label}-{suffix}",
        slug=f"savings-{label}-{suffix}",
    )
    db.add(tenant)
    await db.commit()
    supplier = Supplier.new(
        tenant_id=tenant.id,
        name=f"Supplier {label}",
        normalized_name=f"supplier-{label}",
    )
    item = CanonicalItem.new(tenant_id=tenant.id, name=f"Item {label}", base_unit="each")
    settings = TenantSettings.new(tenant.id)
    async with with_tenant(db, tenant.id):
        observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=datetime(2026, 9, 1, tzinfo=UTC),
            quoted_price=Decimal("1"),
            quoted_unit="each",
            quantity=Decimal("1"),
            currency="USD",
        )
        observation.normalized_unit_price = Decimal("1")
        observation.normalization_status = "normalized"
        db.add_all((supplier, item, settings))
        await db.flush()
        db.add(observation)
        await db.flush()
    return tenant, supplier, item, observation.id


async def _event(  # noqa: PLR0913 -- fixture mirrors all persisted stage amounts
    db: AsyncSession,
    tenant: Tenant,
    supplier: Supplier,
    item: CanonicalItem,
    observation_id: UUID,
    *,
    status: SavingsStage,
    confidence: str = "verified",
    identified: str | None = None,
    agreed: str | None = None,
    realized: str | None = None,
    month: int = 9,
) -> SavingsEvent:
    event_at = datetime(2026, month, 10, tzinfo=UTC)
    event = SavingsEvent.new(
        tenant_id=tenant.id,
        canonical_item_id=item.id,
        supplier_id=supplier.id,
        baseline_price=Decimal("1"),
        baseline_source="invoice",
        baseline_observation_id=observation_id,
        baseline_date=event_at.date(),
        quantity=Decimal("1"),
        currency="USD",
        identified_savings=None if identified is None else Decimal(identified),
        agreed_savings=None if agreed is None else Decimal(agreed),
        realized_savings=None if realized is None else Decimal(realized),
        identified_at=event_at if status != SavingsStage.CANCELLED else None,
        asked_at=event_at
        if status in {SavingsStage.ASKED, SavingsStage.AGREED, SavingsStage.REALIZED}
        else None,
        agreed_at=event_at if status in {SavingsStage.AGREED, SavingsStage.REALIZED} else None,
        realized_at=event_at if status == SavingsStage.REALIZED else None,
        status=status,
        confidence=confidence,
    )
    db.add(event)
    await db.flush()
    return event


def _headers(auth_headers: Callable[..., dict[str, str]], tenant: Tenant) -> dict[str, str]:
    return auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)


@pytest.mark.asyncio
async def test_summary_funnel_counts_event_in_every_reached_stage(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, supplier, item, observation_id = await _tenant(db, "funnel")
    async with with_tenant(db, tenant.id):
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.REALIZED,
            identified="100",
            agreed="30",
            realized="20",
        )
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.IDENTIFIED,
            identified="20",
        )
    response = await client.get("/savings/summary", headers=_headers(auth_headers, tenant))
    assert response.status_code == 200
    body = response.json()
    assert body["identified"] == "120.000000"
    assert body["asked"] == "100.000000"
    assert body["agreed"] == "30.000000"
    assert body["realized"] == "20.000000"


@pytest.mark.asyncio
async def test_probable_separated(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, supplier, item, observation_id = await _tenant(db, "probable")
    async with with_tenant(db, tenant.id):
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.IDENTIFIED,
            identified="40",
            confidence="probable",
        )
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.IDENTIFIED,
            identified="10",
        )
    response = await client.get("/savings/summary", headers=_headers(auth_headers, tenant))
    assert response.status_code == 200
    body = response.json()
    assert body["identified"] == "10.000000"
    assert body["identified_probable"] == "40.000000"


@pytest.mark.asyncio
async def test_cancelled_excluded(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, supplier, item, observation_id = await _tenant(db, "cancelled")
    async with with_tenant(db, tenant.id):
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.CANCELLED,
            identified="999",
            agreed="999",
            realized="999",
        )
    response = await client.get("/savings/summary", headers=_headers(auth_headers, tenant))
    assert response.status_code == 200
    body = response.json()
    assert all(
        Decimal(body[field]) == Decimal("0")
        for field in ("identified", "identified_probable", "asked", "agreed", "realized")
    ), body


def test_schema_has_no_total_field() -> None:
    assert "total" not in SavingsSummary.model_fields
    assert "net" not in SavingsSummary.model_fields
    assert set(SavingsSummary.model_fields) == {
        "identified",
        "identified_probable",
        "asked",
        "agreed",
        "realized",
        "currency",
        "period",
        "unavailable",
        "counts",
        "other_periods",
    }


@pytest.mark.asyncio
async def test_by_supplier_and_month(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, supplier, item, observation_id = await _tenant(db, "breakdown")
    async with with_tenant(db, tenant.id):
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.REALIZED,
            identified="100",
            agreed="50",
            realized="25",
            month=9,
        )
    headers = _headers(auth_headers, tenant)
    supplier_response = await client.get("/savings/by?dimension=supplier", headers=headers)
    month_response = await client.get("/savings/by?dimension=month", headers=headers)
    assert supplier_response.status_code == month_response.status_code == 200
    supplier_row = supplier_response.json()["rows"][0]
    assert supplier_row["supplier_id"] == str(supplier.id)
    assert supplier_row["identified"] == "100.000000"
    month_row = month_response.json()["rows"][0]
    assert month_row["month"] == "2026-09"
    assert month_row["realized"] == "25.000000"


@pytest.mark.asyncio
async def test_events_csv_columns(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, supplier, item, observation_id = await _tenant(db, "csv")
    async with with_tenant(db, tenant.id):
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.IDENTIFIED,
            identified="15",
        )
    response = await client.get("/savings/events.csv", headers=_headers(auth_headers, tenant))
    assert response.status_code == 200
    columns = response.text.splitlines()[0].split(",")
    assert columns == list(SavingsEventRead.model_fields)
    assert "total" not in columns
    assert "net" not in columns


@pytest.mark.asyncio
async def test_identified_event_carries_the_price_it_was_found_at(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """#797: a cheaper quote's or another invoice's price, so Savings reads "1.000 to 0.488";
    an anomaly's alternative is the raised price, and an event with no opportunity has none."""

    tenant, supplier, item, observation_id = await _tenant(db, "found")
    async with with_tenant(db, tenant.id):
        quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            quoted_at=datetime(2026, 10, 12, tzinfo=UTC).date(),
            currency="USD",
        )
        db.add(quote)
        await db.flush()
        line = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=quote.id,
            line_no=1,
            supplier_description="Nitrile gloves, medium",
            quoted_price=Decimal("0.488"),
            quoted_unit="each",
            currency="USD",
        )
        line.normalized_unit_price = Decimal("0.488")
        raised = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=datetime(2026, 10, 1, tzinfo=UTC),
            quoted_price=Decimal("1.2"),
            quoted_unit="each",
            quantity=Decimal("1"),
            currency="USD",
        )
        raised.normalized_unit_price = Decimal("1.2")
        db.add_all((line, raised))
        await db.flush()
        expected: dict[UUID, str | None] = {}
        for kind, alternative_type, alternative_id, found in (
            (OpportunityKind.CHEAPER_QUOTE, "quote_line", line.id, "0.488"),
            (OpportunityKind.ANOMALY, "price_observation", raised.id, None),
        ):
            opportunity = Opportunity.new(
                tenant_id=tenant.id,
                kind=kind,
                canonical_item_id=item.id,
                supplier_id=supplier.id,
                baseline_observation_id=observation_id,
                alternative_type=alternative_type,
                alternative_id=alternative_id,
                confidence="verified",
                currency="USD",
                annual_volume=Decimal("1"),
                dedupe_key=f"{kind}:{alternative_id}",
                last_scanned_at=datetime.now(UTC),
            )
            db.add(opportunity)
            await db.flush()
            event = await _event(
                db, tenant, supplier, item, observation_id, status=SavingsStage.IDENTIFIED
            )
            event.opportunity_id = opportunity.id
            expected[event.id] = found
        unlinked = await _event(
            db, tenant, supplier, item, observation_id, status=SavingsStage.IDENTIFIED
        )
        expected[unlinked.id] = None
        await db.flush()

    response = await client.get("/savings/events", headers=_headers(auth_headers, tenant))
    assert response.status_code == 200, response.text
    found_prices = {
        UUID(row["id"]): row["found_price"] and Decimal(row["found_price"])
        for row in response.json()
    }
    assert found_prices == {
        key: None if value is None else Decimal(value) for key, value in expected.items()
    }


@pytest.mark.asyncio
async def test_events_follow_the_period(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """#611: an event is listed for a period when any of its stages was reached in it."""

    tenant, supplier, item, observation_id = await _tenant(db, "events-period")
    async with with_tenant(db, tenant.id):
        september = await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.REALIZED,
            identified="10",
            agreed="10",
            realized="10",
            month=9,
        )
        october = await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.IDENTIFIED,
            identified="20",
            month=10,
        )
        september_id, october_id = str(september.id), str(october.id)
    headers = _headers(auth_headers, tenant)

    q3 = await client.get("/savings/events?from=2026-07-01&to=2026-09-30", headers=headers)
    q4 = await client.get("/savings/events?from=2026-10-01&to=2026-12-31", headers=headers)
    csv_q4 = await client.get("/savings/events.csv?from=2026-10-01&to=2026-12-31", headers=headers)
    unbounded = await client.get("/savings/events", headers=headers)
    inverted = await client.get("/savings/events?from=2026-09-01&to=2026-07-31", headers=headers)

    assert [row["id"] for row in q3.json()] == [september_id]
    assert [row["id"] for row in q4.json()] == [october_id]
    assert september_id not in csv_q4.text
    assert october_id in csv_q4.text
    assert {row["id"] for row in unbounded.json()} == {september_id, october_id}
    assert inverted.status_code == 422


@pytest.mark.asyncio
async def test_summary_sums_stage_events_into_mock_figures(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, supplier, item, observation_id = await _tenant(db, "mock")
    async with with_tenant(db, tenant.id):
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.IDENTIFIED,
            identified="16800",
        )
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.ASKED,
            identified="31400",
            month=9,
        )
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.AGREED,
            identified="0",
            agreed="12900",
            month=9,
        )
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.REALIZED,
            identified="0",
            agreed="0",
            realized="6150",
            month=9,
        )
    response = await client.get("/savings/summary", headers=_headers(auth_headers, tenant))
    assert response.status_code == 200
    body = response.json()
    assert body["identified"] == "48200.000000"
    assert body["asked"] == "31400.000000"
    assert body["agreed"] == "12900.000000"
    assert body["realized"] == "6150.000000"


@pytest.mark.asyncio
async def test_missing_fx_rate_is_unavailable_not_zero(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """A stage whose amounts cannot be converted is refused, never shown as 0 (#646)."""

    tenant, supplier, item, observation_id = await _tenant(db, "no-fx")
    async with with_tenant(db, tenant.id):
        # A row saved before ISO validation existed: no FX rate can ever reach it.
        await db.execute(
            update(TenantSettings)
            .where(TenantSettings.tenant_id == tenant.id)
            .values(base_currency="ZZZ")
        )
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.AGREED,
            identified="100",
            agreed="30",
        )
    headers = _headers(auth_headers, tenant)
    response = await client.get("/savings/summary", headers=headers)
    by_supplier = await client.get("/savings/by?dimension=supplier", headers=headers)

    assert response.status_code == 200
    body = response.json()
    for stage in ("identified", "asked", "agreed"):
        assert body[stage] is None, body
        assert "ZZZ" in body["unavailable"][stage]
    # Nothing to convert is a real zero, not an unavailable stage.
    assert Decimal(body["realized"]) == Decimal("0")
    assert Decimal(body["identified_probable"]) == Decimal("0")
    assert set(body["unavailable"]) == {"identified", "asked", "agreed"}
    row = by_supplier.json()["rows"][0]
    assert row["identified"] is None
    assert row["agreed"] is None
    assert Decimal(row["realized"]) == Decimal("0")


@pytest.mark.asyncio
async def test_summary_counts_each_stage_and_the_events_in_other_periods(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Each stage counts the savings it sums; an empty period counts those elsewhere (#793)."""

    tenant, supplier, item, observation_id = await _tenant(db, "counts")
    async with with_tenant(db, tenant.id):
        for status in (SavingsStage.IDENTIFIED, SavingsStage.ASKED, SavingsStage.REALIZED):
            await _event(db, tenant, supplier, item, observation_id, status=status, identified="10")
        await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.IDENTIFIED,
            identified="5",
            confidence="probable",
        )
    headers = _headers(auth_headers, tenant)

    summary = "/savings/summary?from={}&to={}"
    q3 = (await client.get(summary.format("2026-07-01", "2026-09-30"), headers=headers)).json()
    q1 = (await client.get(summary.format("2026-01-01", "2026-03-31"), headers=headers)).json()

    # Probable is not counted with verified identified, like its amount.
    assert q3["counts"] == {"identified": 3, "asked": 2, "agreed": 1, "realized": 1}
    assert q3["other_periods"] == 0
    assert q1["counts"] == {"identified": 0, "asked": 0, "agreed": 0, "realized": 0}
    assert q1["other_periods"] == 4


@pytest.mark.asyncio
async def test_events_name_who_approved(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """The savings list names the approver, not an approval id (#793)."""

    tenant, supplier, item, observation_id = await _tenant(db, "approver")
    suffix = uuid4().hex[:10]
    user = AppUser(auth_user_id=f"savings-approver-{suffix}", email=f"lena-{suffix}@example.test")
    user.name = "Lena Fischer"
    db.add(user)
    await db.commit()
    async with with_tenant(db, tenant.id):
        approved = await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.AGREED,
            identified="10",
            agreed="10",
        )
        approval = Approval.new(
            tenant_id=tenant.id,
            subject_type="negotiation_message",
            subject_id=uuid4(),
            risk_tier=RiskTier.MEDIUM,
            requested_by=user.id,
            reason="ask",
            status=ApprovalStatus.APPROVED,
            decided_by=user.id,
            decided_at=datetime(2026, 9, 10, tzinfo=UTC),
        )
        db.add(approval)
        await db.flush()
        approved.approval_id = approval.id
        unapproved = await _event(
            db,
            tenant,
            supplier,
            item,
            observation_id,
            status=SavingsStage.IDENTIFIED,
            identified="10",
        )
        approved_id, unapproved_id = str(approved.id), str(unapproved.id)

    rows = (await client.get("/savings/events", headers=_headers(auth_headers, tenant))).json()

    by_id = {row["id"]: row["approved_by"] for row in rows}
    assert by_id == {approved_id: "Lena Fischer", unapproved_id: None}


COVERS = [
    "GET /savings/by",
    "GET /savings/events.csv",
    "GET /savings/summary",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/savings/summary", "/savings/by?dimension=month"])
@pytest.mark.parametrize("bounds", [{"to": "9999-12-31"}, {"from": "0001-01-01"}])
async def test_period_to_max_date_is_422_not_500(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    path: str,
    bounds: dict[str, str],
) -> None:
    """The period picker can send 9999-12; the exclusive upper bound used to overflow (#608)."""

    tenant, _, _, _ = await _tenant(db, "period-bounds")

    response = await client.get(path, headers=_headers(auth_headers, tenant), params=bounds)

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"
