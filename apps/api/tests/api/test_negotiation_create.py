"""Create and target a negotiation from a verified opportunity (issue #252)."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
from app.db.tenant import with_tenant
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation
from app.models.opportunity import Opportunity
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.quote import QuoteLine, SupplierQuote
from app.models.savings import SavingsEvent
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from sqlalchemy.ext.asyncio import AsyncSession


def _headers(
    tenant: Tenant,
    auth_headers: Callable[..., dict[str, str]],
    *,
    user_id: str = "negotiation-buyer",
) -> dict[str, str]:
    return auth_headers(
        tenant.id,
        "buyer",
        user_id=user_id,
        org_id=tenant.auth_org_id,
    )


async def _fixture(
    db: AsyncSession,
    label: str,
    *,
    confidence: str = "verified",
    supplier_score: Decimal | None = Decimal("74"),
) -> tuple[Tenant, Opportunity, SavingsEvent]:
    """One opportunity matching the mock's 0.520 baseline and 0.488 quote."""

    suffix = uuid4().hex[:10]
    tenant = Tenant.new(
        name=f"Negotiation create {label} {suffix}",
        auth_org_id=f"neg-create-{label}-{suffix}",
    )
    db.add(tenant)
    await db.commit()

    async with with_tenant(db, tenant.id):
        baseline_supplier = Supplier.new(
            tenant_id=tenant.id,
            name="Apex Packaging Co",
            normalized_name=f"apex-{suffix}",
        )
        alternative_supplier = Supplier.new(
            tenant_id=tenant.id,
            name="Meridian Supplies",
            normalized_name=f"meridian-{suffix}",
        )
        alternative_supplier.score = supplier_score
        item = CanonicalItem.new(
            tenant_id=tenant.id,
            name="Nitrile gloves, medium",
            base_unit="each",
        )
        db.add_all([baseline_supplier, alternative_supplier, item])
        await db.flush()

        baseline = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=baseline_supplier.id,
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=datetime(2026, 9, 1, tzinfo=UTC),
            quoted_price=Decimal("0.520"),
            quoted_unit="each",
            quantity=Decimal("120000"),
            currency="USD",
        )
        baseline.normalized_unit_price = Decimal("0.520")
        baseline.normalization_status = NormalizationStatus.NORMALIZED.value
        db.add(baseline)
        await db.flush()

        quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=alternative_supplier.id,
            quoted_at=date(2026, 9, 4),
            currency="USD",
        )
        db.add(quote)
        await db.flush()
        quote_line = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=quote.id,
            line_no=1,
            supplier_description="Nitrile gloves, medium",
            canonical_item_id=item.id,
            quoted_price=Decimal("0.488"),
            quoted_unit="each",
            currency="USD",
        )
        quote_line.normalized_unit_price = Decimal("0.488")
        quote_line.normalization_status = NormalizationStatus.NORMALIZED.value
        db.add(quote_line)
        await db.flush()

        opportunity = Opportunity.new(
            tenant_id=tenant.id,
            kind="cheaper_quote",
            supplier_id=alternative_supplier.id,
            canonical_item_id=item.id,
            baseline_observation_id=baseline.id,
            alternative_type="quote_line",
            alternative_id=quote_line.id,
            confidence=confidence,
            identified_savings=Decimal("3840"),
            currency="USD",
            annual_volume=Decimal("120000"),
            dedupe_key=f"negotiation-create:{suffix}",
            last_scanned_at=datetime.now(UTC),
        )
        db.add(opportunity)
        await db.flush()

        savings = SavingsEvent.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=alternative_supplier.id,
            opportunity_id=opportunity.id,
            baseline_price=Decimal("0.520"),
            baseline_source="price_observation",
            baseline_observation_id=baseline.id,
            baseline_date=date(2026, 9, 1),
            quantity=Decimal("120000"),
            currency="USD",
            identified_savings=Decimal("3840"),
            identified_at=datetime.now(UTC),
        )
        db.add(savings)
        await db.flush()

    return tenant, opportunity, savings


async def _create(
    client: httpx.AsyncClient,
    tenant: Tenant,
    opportunity: Opportunity,
    auth_headers: Callable[..., dict[str, str]],
    *,
    user_id: str = "negotiation-buyer",
) -> httpx.Response:
    return await client.post(
        f"/opportunities/{opportunity.id}/negotiate",
        headers=_headers(tenant, auth_headers, user_id=user_id),
    )


async def test_create_from_verified_opportunity_sets_snapshots_and_status(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, opportunity, savings = await _fixture(db, "verified")

    response = await _create(client, tenant, opportunity, auth_headers, user_id="create-owner")

    assert response.status_code == 201
    body = response.json()
    assert body["opportunity_id"] == str(opportunity.id)
    assert body["state"] == "INITIATED"
    assert Decimal(body["baseline_price"]) == Decimal("0.520")
    assert Decimal(body["reference_price"]) == Decimal("0.488")
    assert body["currency"] == "USD"

    async with with_tenant(db, tenant.id):
        negotiation = await db.get(Negotiation, UUID(body["id"]))
        await db.refresh(opportunity)
        await db.refresh(savings)
    assert negotiation is not None
    assert negotiation.owner_user_id == UUID(body["owner_user_id"])
    assert opportunity.status == "negotiating"
    assert savings.status == "identified"


async def test_probable_opportunity_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, opportunity, _ = await _fixture(db, "probable", confidence="probable")

    response = await _create(client, tenant, opportunity, auth_headers)

    assert response.status_code == 409
    body = response.json()
    assert body["type"] == "opportunity_not_verified"
    assert body["detail"] == "resolve the assumption in review first"


async def test_supplier_below_min_score_409_with_violation(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, opportunity, _ = await _fixture(db, "low-score", supplier_score=Decimal("59"))

    response = await _create(client, tenant, opportunity, auth_headers)

    assert response.status_code == 409
    body = response.json()
    assert body["type"] == "supplier_score_below_min"
    assert body["extensions"]["violations"] == [
        {
            "code": "supplier_score_below_min",
            "detail": "Supplier score is below the tenant's minimum.",
            "limit": 60,
            "actual": 59,
        }
    ]


async def test_target_order_validation_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, opportunity, _ = await _fixture(db, "target-order")
    created = await _create(client, tenant, opportunity, auth_headers)
    assert created.status_code == 201

    response = await client.post(
        f"/negotiations/{created.json()['id']}/target",
        headers=_headers(tenant, auth_headers),
        json={"target_price": "0.480", "walk_away_price": "0.475"},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "target_price_order_invalid"


async def test_target_outside_policy_409(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, opportunity, _ = await _fixture(db, "outside-policy")
    created = await _create(client, tenant, opportunity, auth_headers)
    assert created.status_code == 201

    response = await client.post(
        f"/negotiations/{created.json()['id']}/target",
        headers=_headers(tenant, auth_headers),
        json={"target_price": "0.400", "walk_away_price": "0.475"},
    )

    assert response.status_code == 409
    body = response.json()
    assert body["type"] == "concession_exceeds_limit"
    assert body["extensions"]["violations"][0]["code"] == "concession_exceeds_limit"


async def test_target_ok_transitions_to_target_set(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, opportunity, _ = await _fixture(db, "target-ok")
    created = await _create(client, tenant, opportunity, auth_headers)
    assert created.status_code == 201

    response = await client.post(
        f"/negotiations/{created.json()['id']}/target",
        headers=_headers(tenant, auth_headers),
        json={"target_price": "0.455", "walk_away_price": "0.475"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "TARGET_SET"
    assert Decimal(body["target_price"]) == Decimal("0.455")
    assert Decimal(body["walk_away_price"]) == Decimal("0.475")


async def test_detail_includes_policy_floor_0_42944(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, opportunity, _ = await _fixture(db, "policy-floor")
    created = await _create(client, tenant, opportunity, auth_headers)
    assert created.status_code == 201

    response = await client.get(
        f"/negotiations/{created.json()['id']}",
        headers=_headers(tenant, auth_headers),
    )

    assert response.status_code == 200
    body = response.json()
    assert Decimal(body["policy_floor"]) == Decimal("0.42944")
    assert body["messages"] == []
    assert body["approvals"] == []
    assert body["evidence_exclusions_count"] == 0


async def test_cross_tenant_404(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant_a, opportunity, _ = await _fixture(db, "cross-a")
    created = await _create(client, tenant_a, opportunity, auth_headers)
    assert created.status_code == 201
    tenant_b = Tenant.new(
        name=f"Negotiation cross tenant {uuid4().hex[:8]}",
        auth_org_id=f"neg-create-cross-b-{uuid4().hex[:10]}",
    )
    db.add(tenant_b)
    await db.commit()

    response = await client.get(
        f"/negotiations/{created.json()['id']}",
        headers=_headers(tenant_b, auth_headers),
    )

    assert response.status_code == 404


COVERS = [
    "GET /negotiations/{negotiation_id}",
    "POST /negotiations/{negotiation_id}/target",
    "POST /opportunities/{opportunity_id}/negotiate",
]
