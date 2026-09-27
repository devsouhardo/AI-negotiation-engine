"""Counter reassessment and buyer acceptance endpoints."""

from collections.abc import Callable
from decimal import Decimal
from typing import Literal
from uuid import uuid4

import httpx
from app.db.tenant import with_tenant
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from sqlalchemy.ext.asyncio import AsyncSession


async def _fixture(
    db: AsyncSession,
    label: str,
    *,
    round: int = 1,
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


async def test_accept_counter_records_written_reference(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, message = await _fixture(db, "accept-counter")

    response = await client.post(
        f"/negotiations/{negotiation.id}/accept-counter",
        headers=_headers(tenant, auth_headers, user_id="accept-buyer"),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "ACCEPT"
    assert body["written_confirmation_message_id"] == str(message.id)

    async with with_tenant(db, tenant.id):
        updated = await db.get(Negotiation, negotiation.id)
        accepted_message = await db.get(NegotiationMessage, message.id)
    assert updated is not None
    assert accepted_message is not None
    assert accepted_message.classification is not None
    assert accepted_message.classification["written_confirmation"] is True
    assert accepted_message.classification["written_confirmation_reference"] == str(message.id)


COVERS = [
    "POST /negotiations/{negotiation_id}/accept-counter",
    "POST /negotiations/{negotiation_id}/reassess",
]
