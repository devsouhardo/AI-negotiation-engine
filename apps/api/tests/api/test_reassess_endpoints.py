"""Counter reassessment and buyer acceptance endpoints."""

from collections.abc import Callable
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

import httpx
from app.db.tenant import with_tenant
from app.models.approval import Approval
from app.models.audit import AuditLog
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _fixture(
    db: AsyncSession,
    label: str,
    *,
    round: int = 1,
    effective_from: str | None = None,
) -> tuple[Tenant, Negotiation, NegotiationMessage]:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(
        name=f"Reassess {label} {suffix}",
        auth_org_id=f"reassess-{label}-{suffix}",
    )
    user = AppUser(
        auth_user_id=f"reassess-user-{label}-{suffix}",
        email=f"{label}-{suffix}@example.test",
    )
    db.add_all([tenant, user])
    await db.flush()
    await db.commit()

    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id,
            name="Meridian Supplies",
            normalized_name=f"meridian-{suffix}",
        )
        supplier.score = Decimal("74")
        item = CanonicalItem.new(
            tenant_id=tenant.id,
            name="Nitrile gloves, medium",
            base_unit="each",
        )
        db.add_all([supplier, item])
        await db.flush()
        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,
            currency="USD",
            state=NegotiationState.COUNTER,
            round=round,
            target_price=Decimal("0.455"),
            walk_away_price=Decimal("0.475"),
            reference_price=Decimal("0.488"),
        )
        db.add(negotiation)
        await db.flush()
        message = NegotiationMessage.new(
            tenant_id=tenant.id,
            negotiation_id=negotiation.id,
            round=round,
            direction="in",
            status="received",
            body="We can do 0.468 DAP, Net 30.",
            classification={
                "kind": "counter",
                "counter_price": "0.468",
                "quoted_span": "0.468 DAP, Net 30",
                **({} if effective_from is None else {"effective_from": effective_from}),
            },
        )
        db.add(message)
        await db.flush()

    return tenant, negotiation, message


def _headers(
    tenant: Tenant,
    auth_headers: Callable[..., dict[str, str]],
    *,
    user_id: str,
    role: Literal["admin", "buyer"] = "buyer",
) -> dict[str, str]:
    return auth_headers(
        tenant.id,
        role,
        user_id=user_id,
        org_id=tenant.auth_org_id,
    )


async def test_reassess_increments_round_and_prefills_target(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, _ = await _fixture(db, "ask-again", round=1)

    response = await client.post(
        f"/negotiations/{negotiation.id}/reassess",
        headers=_headers(tenant, auth_headers, user_id="reassess-buyer"),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "ask_again"
    assert Decimal(body["proposed_target"]) == Decimal("0.46")
    assert body["state"] == "TARGET_SET"
    assert body["round"] == 2
    assert Decimal(body["target_price"]) == Decimal("0.46")

    async with with_tenant(db, tenant.id):
        updated = await db.get(Negotiation, negotiation.id)
    assert updated is not None
    assert updated.round == 2
    assert updated.state == NegotiationState.TARGET_SET.value


async def _approval(db: AsyncSession, tenant: Tenant, approval_id: str) -> Approval:
    async with with_tenant(db, tenant.id):
        approval = await db.get(Approval, UUID(approval_id))
    assert approval is not None
    return approval


async def _audit_actions(db: AsyncSession, tenant: Tenant, entity_id: UUID) -> list[str]:
    async with with_tenant(db, tenant.id):
        rows = (
            await db.scalars(
                select(AuditLog)
                .where(AuditLog.entity_id == entity_id)
                .order_by(AuditLog.created_at, AuditLog.id)
            )
        ).all()
    return [f"{row.action}:{(row.after or {}).get('event', '')}".rstrip(":") for row in rows]


async def test_accept_counter_waits_on_approval_then_agrees_from_its_date(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """The mock's "Accept 4.620, needs approval": nothing is agreed until it is approved."""

    tenant, negotiation, message = await _fixture(db, "accept-counter")
    buyer = _headers(tenant, auth_headers, user_id="accept-buyer")

    response = await client.post(
        f"/negotiations/{negotiation.id}/accept-counter",
        headers=buyer,
        json={"agreed_from": "2026-11-01"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "COUNTER"
    assert body["agreed_from"] is None
    assert body["counter_message_id"] == str(message.id)
    approval = body["approval"]
    assert approval["status"] == "pending"
    assert approval["action"] == "accept_counter"
    assert approval["agreed_from"] == "2026-11-01"
    assert approval["subject_id"] == str(message.id)
    assert approval["subject_summary"] == (
        "Accept Meridian Supplies's counter, Nitrile gloves, medium, 0.468 USD"
    )
    # A buyer cannot decide the medium accept they asked for.
    assert approval["allowed_actions"] == []
    async with with_tenant(db, tenant.id):
        unagreed = await db.get(NegotiationMessage, message.id)
    assert unagreed is not None and unagreed.classification is not None
    assert "written_confirmation" not in unagreed.classification

    admin = _headers(tenant, auth_headers, user_id="accept-admin", role="admin")
    approved = await client.post(f"/approvals/{approval['id']}/approve", headers=admin)

    assert approved.status_code == 200
    detail = (await client.get(f"/negotiations/{negotiation.id}", headers=buyer)).json()
    assert detail["state"] == "ACCEPT"
    assert detail["agreed_from"] == "2026-11-01"
    assert Decimal(detail["target_price"]) == Decimal("0.468")
    async with with_tenant(db, tenant.id):
        accepted = await db.get(NegotiationMessage, message.id)
    assert accepted is not None and accepted.classification is not None
    assert accepted.classification["written_confirmation"] is True
    assert accepted.classification["written_confirmation_reference"] == str(message.id)
    assert "negotiation.transition:accept_counter" in await _audit_actions(
        db, tenant, negotiation.id
    )


async def test_accept_counter_again_supersedes_the_pending_request(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """The buyer edits the start date before approval: the old request is withdrawn, audited."""

    tenant, negotiation, _ = await _fixture(db, "accept-again")
    buyer = _headers(tenant, auth_headers, user_id="again-buyer")
    path = f"/negotiations/{negotiation.id}/accept-counter"

    first = (await client.post(path, headers=buyer, json={"agreed_from": "2026-11-01"})).json()
    second = (await client.post(path, headers=buyer, json={"agreed_from": "2026-12-01"})).json()

    assert second["approval"]["agreed_from"] == "2026-12-01"
    withdrawn = await _approval(db, tenant, first["approval"]["id"])
    assert withdrawn.status == "cancelled"
    assert "approval.withdrawn" in await _audit_actions(db, tenant, withdrawn.id)


async def test_rejected_accept_leaves_the_counter_open(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, _ = await _fixture(db, "accept-reject")
    buyer = _headers(tenant, auth_headers, user_id="reject-buyer")
    accepted = await client.post(f"/negotiations/{negotiation.id}/accept-counter", headers=buyer)
    approval_id = accepted.json()["approval"]["id"]

    admin = _headers(tenant, auth_headers, user_id="reject-admin", role="admin")
    rejected = await client.post(
        f"/approvals/{approval_id}/reject", headers=admin, json={"reason": "Too high"}
    )

    assert rejected.status_code == 200
    detail = (await client.get(f"/negotiations/{negotiation.id}", headers=buyer)).json()
    assert detail["state"] == "COUNTER"
    assert detail["agreed_from"] is None
    assert Decimal(detail["target_price"]) == Decimal("0.455")


async def test_detail_states_the_counter_against_the_target(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """ "Read as a counter at 0.468, 2.9% above your target": every number from the API."""

    tenant, negotiation, message = await _fixture(db, "counter-detail", effective_from="2026-11-01")

    response = await client.get(
        f"/negotiations/{negotiation.id}",
        headers=_headers(tenant, auth_headers, user_id="detail-buyer"),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["email_subject"] == f"Negotiation ask - ref {negotiation.id}"
    assert body["counter"] == {
        "message_id": str(message.id),
        "price": "0.468",
        "pct_from_target": "2.9",
        "accept_needs_approval": True,
        # The supplier's own start date, when the reply names one.
        "agreed_from_default": "2026-11-01",
    }


async def test_reclassify_a_counter_as_an_acceptance(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """ "Not a counter?": the reply goes back through the classify step, both moves audited."""

    tenant, negotiation, message = await _fixture(db, "reclassify-accept")
    buyer = _headers(tenant, auth_headers, user_id="reclassify-buyer")
    pending = await client.post(f"/negotiations/{negotiation.id}/accept-counter", headers=buyer)

    response = await client.post(
        f"/negotiations/{negotiation.id}/reclassify", headers=buyer, json={"kind": "accept"}
    )

    assert response.status_code == 200
    assert response.json()["state"] == "ACCEPT"
    async with with_tenant(db, tenant.id):
        reread = await db.get(NegotiationMessage, message.id)
    assert reread is not None
    assert reread.classification == {
        "kind": "accept",
        "source": "manual",
        "reclassified_from": "counter",
        "quoted_span": "0.468 DAP, Net 30",
        "counter_price": "0.455000",
    }
    withdrawn = await _approval(db, tenant, pending.json()["approval"]["id"])
    assert withdrawn.status == "cancelled"
    actions = await _audit_actions(db, tenant, negotiation.id)
    assert actions[-2:] == [
        "negotiation.transition:reclassify",
        "negotiation.transition:classify_accept",
    ]


async def test_reclassify_as_a_counter_needs_a_price_and_only_from_counter(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, _ = await _fixture(db, "reclassify-counter")
    buyer = _headers(tenant, auth_headers, user_id="reclassify-counter-buyer")
    path = f"/negotiations/{negotiation.id}/reclassify"

    missing = await client.post(path, headers=buyer, json={"kind": "counter"})
    declined = await client.post(path, headers=buyer, json={"kind": "reject"})
    again = await client.post(path, headers=buyer, json={"kind": "accept"})

    assert missing.status_code == 422
    assert declined.status_code == 200
    assert declined.json()["state"] == "REJECT"
    assert again.status_code == 409
    assert again.json()["type"] == "illegal_transition"


COVERS = [
    "GET /negotiations/{negotiation_id}",
    "POST /negotiations/{negotiation_id}/accept-counter",
    "POST /negotiations/{negotiation_id}/reassess",
    "POST /negotiations/{negotiation_id}/reclassify",
]
