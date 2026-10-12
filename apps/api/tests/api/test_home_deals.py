"""Home's deals in motion (#774): one deal per stage, its sentence fields and its action."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
from app.db.tenant import with_tenant
from app.models.approval import Approval
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState, RiskTier
from app.models.opportunity import Opportunity
from app.models.price_observation import PriceObservation, SourceType
from app.models.savings import SavingsEvent, SavingsStage
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.services.deals import DEALS_LIMIT
from app.services.review import route_to_review
from sqlalchemy.ext.asyncio import AsyncSession

from tests.api.test_approvals import _tenant

COVERS = ["GET /home/deals"]

Headers = Callable[..., dict[str, str]]


class _World:
    """A tenant with one buyer, one supplier, one item and an invoice baseline."""

    def __init__(self, tenant: Tenant, user_id: UUID, headers: dict[str, str]) -> None:
        self.tenant = tenant
        self.user_id = user_id
        self.headers = headers
        self.supplier: Supplier
        self.item: CanonicalItem
        self.observation: PriceObservation


async def _world(
    db: AsyncSession, client: httpx.AsyncClient, auth_headers: Headers, label: str
) -> _World:
    tenant = await _tenant(db, f"home-{label}")
    headers = auth_headers(tenant.id, "buyer", user_id=f"home-{label}", org_id=tenant.auth_org_id)
    me = await client.get("/me", headers=headers)
    assert me.status_code == 200
    world = _World(tenant, UUID(me.json()["user_id"]), headers)
    async with with_tenant(db, tenant.id):
        world.supplier = Supplier.new(
            tenant_id=tenant.id, name="Bluepeak Logistics", normalized_name=f"bp-{uuid4().hex[:8]}"
        )
        world.item = CanonicalItem.new(
            tenant_id=tenant.id, name="Stretch film 500mm", base_unit="each"
        )
        db.add_all([world.supplier, world.item])
        await db.flush()
        world.observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=world.item.id,
            supplier_id=world.supplier.id,
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=datetime.now(UTC),
            quoted_price=Decimal("4.85"),
            quoted_unit="each",
            currency="USD",
        )
        world.observation.normalized_unit_price = Decimal("4.850000")
        db.add(world.observation)
        await db.flush()
    return world


def _negotiation(world: _World, state: NegotiationState, **fields: object) -> Negotiation:
    negotiation = Negotiation.new(
        tenant_id=world.tenant.id,
        supplier_id=world.supplier.id,
        canonical_item_id=world.item.id,
        owner_user_id=world.user_id,
        currency="USD",
        state=state,
        target_price=Decimal("4.550000"),
    )
    for name, value in fields.items():
        setattr(negotiation, name, value)
    return negotiation


def _savings(world: _World, status: SavingsStage, **fields: object) -> SavingsEvent:
    now = datetime.now(UTC)
    return SavingsEvent.new(
        tenant_id=world.tenant.id,
        canonical_item_id=world.item.id,
        supplier_id=world.supplier.id,
        baseline_price=Decimal("4.85"),
        baseline_source="invoice",
        baseline_observation_id=world.observation.id,
        baseline_date=now.date(),
        quantity=Decimal("10000"),
        currency="USD",
        agreed_price=Decimal("4.680000"),
        agreed_savings=Decimal("1700.00"),
        agreed_at=now - timedelta(days=3),
        status=status,
        **fields,  # type: ignore[arg-type]
    )


async def _deals(client: httpx.AsyncClient, world: _World) -> list[dict[str, object]]:
    response = await client.get("/home/deals", headers=world.headers)
    assert response.status_code == 200, response.text
    body: list[dict[str, object]] = response.json()
    return body


def _by_event(deals: list[dict[str, object]]) -> dict[object, dict[str, object]]:
    return {deal["event"]: deal for deal in deals}


async def test_check_stage_lists_the_questions_that_block_a_comparison(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Headers
) -> None:
    world = await _world(db, client, auth_headers, "check")
    async with with_tenant(db, world.tenant.id):
        pack = ItemPack.new(
            tenant_id=world.tenant.id,
            canonical_item_id=world.item.id,
            pack_name="case",
            units_per_pack=Decimal("1000"),
        )
        catalog = CatalogItem.new(
            tenant_id=world.tenant.id,
            supplier_id=world.supplier.id,
            supplier_sku=None,
            description="Stretch wrap 500",
        )
        db.add_all([pack, catalog])
        await db.flush()
        pack_review = await route_to_review(
            db,
            kind="pack_unresolved",
            subject_type="item_pack",
            subject_id=pack.id,
            reason="Normalization requires review: pack_unconfirmed",
        )
        await route_to_review(
            db,
            kind="item_match",
            subject_type="catalog_item",
            subject_id=catalog.id,
            reason="Map this item",
        )
        # A held document is not a deal: it belongs to "Also needs you".
        await route_to_review(
            db, kind="sender_mismatch", subject_type="document", subject_id=uuid4(), reason="x"
        )

    deals = _by_event(await _deals(client, world))

    assert set(deals) == {"pack_unknown", "item_unmapped"}
    pack_deal = deals["pack_unknown"]
    assert pack_deal["stage"] == "check"
    assert pack_deal["state"] == "waiting_on_you"
    assert pack_deal["action"] == "answer_question"
    assert pack_deal["item_name"] == "Stretch film 500mm"
    assert pack_deal["pack_name"] == "case"
    assert Decimal(str(pack_deal["units_per_pack"])) == Decimal(1000)
    assert pack_deal["review_item_id"] == str(pack_review.id)
    unmapped = deals["item_unmapped"]
    assert unmapped["item_name"] == "Stretch wrap 500"
    assert unmapped["supplier_name"] == "Bluepeak Logistics"


async def test_find_stage_shows_open_savings_and_never_an_unverified_number(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Headers
) -> None:
    world = await _world(db, client, auth_headers, "find")
    async with with_tenant(db, world.tenant.id):
        for confidence, savings, status in (
            ("verified", Decimal("3800.04"), "open"),
            ("unverified", None, "open"),
            ("verified", Decimal("99"), "dismissed"),
        ):
            db.add(
                Opportunity.new(
                    tenant_id=world.tenant.id,
                    kind="cheaper_quote",
                    supplier_id=world.supplier.id,
                    canonical_item_id=world.item.id,
                    alternative_type="price_observation",
                    alternative_id=world.observation.id,
                    confidence=confidence,
                    identified_savings=savings,
                    currency="USD",
                    annual_volume=Decimal("10000"),
                    dedupe_key=f"home-find-{confidence}-{status}",
                    last_scanned_at=datetime.now(UTC),
                    status=status,
                )
            )
        await db.flush()

    deals = await _deals(client, world)

    assert [(d["stage"], d["state"], d["action"]) for d in deals] == [
        ("find", "ready", "start_negotiation")
    ] * 2
    verified, unverified = deals
    assert Decimal(str(verified["identified_savings"])) == Decimal("3800.04")
    assert verified["confidence"] == "verified"
    assert verified["opportunity_id"] is not None
    assert unverified["identified_savings"] is None


async def test_negotiate_stage_follows_the_negotiation_state(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Headers
) -> None:
    world = await _world(db, client, auth_headers, "negotiate")
    async with with_tenant(db, world.tenant.id):
        countered = _negotiation(world, NegotiationState.COUNTER)
        db.add_all(
            [
                _negotiation(world, NegotiationState.SENT),
                countered,
                _negotiation(
                    world, NegotiationState.TARGET_SET, draft_requested_at=datetime.now(UTC)
                ),
                _negotiation(world, NegotiationState.ACCEPT),
                _negotiation(world, NegotiationState.CLOSED, closed_outcome="lost"),
            ]
        )
        await db.flush()
        db.add(
            NegotiationMessage.new(
                tenant_id=world.tenant.id,
                negotiation_id=countered.id,
                round=1,
                direction="in",
                status="received",
                body="We can do 4.620.",
                classification={"kind": "counter", "counter_price": "4.620000"},
            )
        )
        await db.flush()

    deals = _by_event(await _deals(client, world))

    assert set(deals) == {
        "waiting_for_reply",
        "supplier_countered",
        "drafting_ask",
        "supplier_accepted",
    }
    assert {d["stage"] for d in deals.values()} == {"negotiate"}
    assert deals["waiting_for_reply"]["state"] == "waiting_on_supplier"
    assert deals["waiting_for_reply"]["action"] == "log_reply"
    assert deals["supplier_countered"]["state"] == "waiting_on_you"
    assert deals["supplier_countered"]["counter_price"] == "4.620000"
    assert deals["supplier_countered"]["negotiation_id"] == str(countered.id)
    assert deals["drafting_ask"]["state"] == "working"
    assert deals["supplier_accepted"]["action"] == "close_deal"


async def test_approve_stage_asks_only_whoever_may_decide(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Headers
) -> None:
    world = await _world(db, client, auth_headers, "approve")
    other = await client.get(
        "/me",
        headers=auth_headers(
            world.tenant.id, "buyer", user_id="home-requester", org_id=world.tenant.auth_org_id
        ),
    )
    requester_id = UUID(other.json()["user_id"])
    approvals: list[Approval] = []
    async with with_tenant(db, world.tenant.id):
        # Low tier asked by a colleague: this buyer decides. High tier is beyond a buyer.
        for tier, round_no in ((RiskTier.LOW, 1), (RiskTier.HIGH, 2)):
            negotiation = _negotiation(world, NegotiationState.WAITING_APPROVAL, round=round_no)
            db.add(negotiation)
            await db.flush()
            message = NegotiationMessage.new(
                tenant_id=world.tenant.id,
                negotiation_id=negotiation.id,
                round=round_no,
                direction="out",
                status="draft",
                body="Draft ask",
            )
            db.add(message)
            await db.flush()
            approval = Approval.new(
                tenant_id=world.tenant.id,
                subject_type="negotiation_message",
                subject_id=message.id,
                risk_tier=tier,
                requested_by=requester_id,
                reason="Ask below the reference",
                subject_snapshot={"target_price": "4.55"},
            )
            db.add(approval)
            approvals.append(approval)
        # Approved and waiting to be sent: no pending approval left.
        db.add(_negotiation(world, NegotiationState.WAITING_APPROVAL, round=3))
        await db.flush()

    deals = {deal["round"]: deal for deal in await _deals(client, world)}

    decide = deals[1]
    assert (decide["stage"], decide["state"], decide["event"], decide["action"]) == (
        "approve",
        "waiting_on_you",
        "decision_needed",
        "decide",
    )
    assert decide["approval_id"] == str(approvals[0].id)
    assert decide["target_price"] == "4.55"
    assert deals[2]["event"] == "waiting_for_approver"
    assert deals[2]["state"] == "waiting_on_approver"
    assert deals[3]["event"] == "ready_to_send"
    assert deals[3]["approval_id"] is None


async def test_prove_stage_realized_waiting_and_not_honoured(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Headers
) -> None:
    world = await _world(db, client, auth_headers, "prove")
    async with with_tenant(db, world.tenant.id):
        realized = _savings(
            world,
            SavingsStage.REALIZED,
            realized_price=Decimal("4.680000"),
            realized_savings=Decimal("1632.00"),
            realized_at=datetime.now(UTC),
            invoice_ids=[uuid4(), uuid4(), uuid4()],
        )
        waiting = _savings(world, SavingsStage.AGREED)
        broken = _savings(world, SavingsStage.AGREED)
        db.add_all([realized, waiting, broken])
        await db.flush()
        issue = await route_to_review(
            db,
            kind="other",
            subject_type="savings_event",
            subject_id=broken.id,
            reason="agreed_price_not_honoured: agreed 4.680 observed 4.850",
            dedupe_key=f"realization:{broken.id}:{world.observation.id}",
        )

    deals = {deal["key"]: deal for deal in await _deals(client, world)}

    done = deals[f"savings:{realized.id}"]
    assert (done["stage"], done["state"], done["action"]) == ("prove", "done", "view_savings")
    assert Decimal(str(done["realized_savings"])) == Decimal("1632.00")
    assert done["invoice_count"] == 3
    pending = deals[f"savings:{waiting.id}"]
    assert (pending["state"], pending["action"]) == ("waiting_on_invoice", "add_invoice")
    assert pending["agreed_price"] == "4.680000"
    flagged = deals[f"savings:{broken.id}"]
    assert (flagged["state"], flagged["event"]) == ("issue", "price_not_honoured")
    assert flagged["invoiced_price"] == "4.850000"
    assert flagged["review_item_id"] == str(issue.id)
    # Most urgent first: the issue, then the open invoice wait, then the done deal.
    assert list(deals) == [
        f"savings:{broken.id}",
        f"savings:{waiting.id}",
        f"savings:{realized.id}",
    ]


async def test_the_list_is_capped_with_needs_you_first(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Headers
) -> None:
    world = await _world(db, client, auth_headers, "cap")
    async with with_tenant(db, world.tenant.id):
        db.add_all(
            [
                _savings(
                    world,
                    SavingsStage.REALIZED,
                    realized_price=Decimal("4.68"),
                    realized_savings=Decimal("1"),
                    realized_at=datetime.now(UTC),
                )
                for _ in range(DEALS_LIMIT)
            ]
        )
        db.add(_negotiation(world, NegotiationState.COUNTER))
        await db.flush()

    deals = await _deals(client, world)

    assert len(deals) == DEALS_LIMIT
    assert deals[0]["event"] == "supplier_countered"


async def test_a_tenant_never_sees_another_tenants_deals(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Headers
) -> None:
    harbor = await _world(db, client, auth_headers, "iso-a")
    nordic = await _world(db, client, auth_headers, "iso-b")
    async with with_tenant(db, harbor.tenant.id):
        db.add_all(
            [_negotiation(harbor, NegotiationState.SENT), _savings(harbor, SavingsStage.AGREED)]
        )
        await db.flush()

    assert len(await _deals(client, harbor)) == 2
    assert await _deals(client, nordic) == []
