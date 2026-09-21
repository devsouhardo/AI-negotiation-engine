"""Approval engine: submit routing per risk tier, approve/reject, role checks."""

from collections.abc import Callable
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
from app.db.tenant import with_tenant
from app.models.approval import Approval
from app.models.audit import AuditLog
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(name=f"Approvals {label} {suffix}", auth_org_id=f"appr-{label}-{suffix}")
    db.add(tenant)
    await db.flush()
    return tenant


async def _owner_user_id(
    client: httpx.AsyncClient, tenant: Tenant, auth_headers: Callable[..., dict[str, str]]
) -> UUID:
    response = await client.get(
        "/me", headers=auth_headers(tenant.id, "buyer", user_id="owner", org_id=tenant.auth_org_id)
    )
    assert response.status_code == 200
    return UUID(response.json()["user_id"])


async def _negotiation(  # noqa: PLR0913 -- test setup helper mirrors negotiation fields
    db: AsyncSession,
    tenant: Tenant,
    owner_user_id: UUID,
    *,
    target_price: Decimal | None = Decimal("50"),
    walk_away_price: Decimal | None = None,
    supplier_score: Decimal | None = Decimal("80"),
) -> Negotiation:
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id, name="Acme Supply", normalized_name=f"acme-{uuid4().hex[:6]}"
        )
        supplier.score = supplier_score
        item = CanonicalItem.new(tenant_id=tenant.id, name="Widget", base_unit="each")
        db.add_all([supplier, item])
        await db.flush()
        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=owner_user_id,
            currency="USD",
            state=NegotiationState.ASK_DRAFTED,
            target_price=target_price,
            walk_away_price=walk_away_price,
        )
        db.add(negotiation)
        await db.flush()
    return negotiation


async def _draft_message(
    db: AsyncSession,
    negotiation: Negotiation,
    *,
    body: str = "Draft ask",
    claims: list[object] | None = None,
    firewall_result: dict[str, object] | None = None,
) -> NegotiationMessage:
    async with with_tenant(db, negotiation.tenant_id):
        message = NegotiationMessage.new(
            tenant_id=negotiation.tenant_id,
            negotiation_id=negotiation.id,
            round=negotiation.round,
            direction="out",
            status="draft",
            body=body,
            claims=[] if claims is None else claims,
            firewall_result={"ok": True} if firewall_result is None else firewall_result,
        )
        db.add(message)
        await db.flush()
    return message


async def _negotiation_state(
    db: AsyncSession, tenant: Tenant, negotiation_id: UUID
) -> NegotiationState:
    async with with_tenant(db, tenant.id):
        negotiation = await db.get(Negotiation, negotiation_id)
    assert negotiation is not None
    return NegotiationState(negotiation.state)


async def _approval_row(db: AsyncSession, tenant: Tenant, approval_id: UUID) -> Approval:
    async with with_tenant(db, tenant.id):
        approval = await db.get(Approval, approval_id)
    assert approval is not None
    return approval


async def _submit(  # noqa: PLR0913 -- test helper threads client, actor and role together
    client: httpx.AsyncClient,
    negotiation: Negotiation,
    tenant: Tenant,
    auth_headers: Callable[..., dict[str, str]],
    *,
    user_id: str = "requester",
    role: str = "buyer",
) -> httpx.Response:
    return await client.post(
        f"/negotiations/{negotiation.id}/submit",
        headers=auth_headers(tenant.id, role, user_id=user_id, org_id=tenant.auth_org_id),
    )


async def test_submit_medium_creates_pending_and_waits(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "medium-pending")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=[{"type": "price_ask", "reference_price": "52", "payment_terms_days": 30}],
    )

    response = await _submit(client, negotiation, tenant, auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["risk_tier"] == "medium"
    assert body["status"] == "pending"
    assert await _negotiation_state(db, tenant, negotiation.id) == NegotiationState.WAITING_APPROVAL


async def test_submit_low_auto_when_policy_allows(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "low-auto")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(db, negotiation, claims=[])

    response = await _submit(client, negotiation, tenant, auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["risk_tier"] == "low"
    assert body["status"] == "auto"
    assert await _negotiation_state(db, tenant, negotiation.id) == NegotiationState.WAITING_APPROVAL


async def test_submit_medium_auto_when_policy_does_not_require(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "medium-auto")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=[{"type": "price_ask", "reference_price": "52", "payment_terms_days": 30}],
    )
    admin_headers = auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id)
    put_response = await client.put(
        "/policy", headers=admin_headers, json={"medium_requires_approval": False}
    )
    assert put_response.status_code == 200

    response = await _submit(client, negotiation, tenant, auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["risk_tier"] == "medium"
    assert body["status"] == "auto"


async def test_high_requires_admin_buyer_403(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "high-buyer-403")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=[{"type": "price_ask", "reference_price": "100", "payment_terms_days": 30}],
    )

    submitted = await _submit(client, negotiation, tenant, auth_headers, user_id="requester")
    assert submitted.status_code == 200
    body = submitted.json()
    assert body["risk_tier"] == "high"
    assert body["status"] == "pending"

    approve = await client.post(
        f"/approvals/{body['id']}/approve",
        headers=auth_headers(tenant.id, "buyer", user_id="other-buyer", org_id=tenant.auth_org_id),
    )

    assert approve.status_code == 403


async def test_requester_cannot_approve_own_high(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "high-self")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=[{"type": "price_ask", "reference_price": "100", "payment_terms_days": 30}],
    )

    submitted = await _submit(
        client, negotiation, tenant, auth_headers, user_id="admin-requester", role="admin"
    )
    assert submitted.status_code == 200
    body = submitted.json()
    assert body["risk_tier"] == "high"

    approve = await client.post(
        f"/approvals/{body['id']}/approve",
        headers=auth_headers(
            tenant.id, "admin", user_id="admin-requester", org_id=tenant.auth_org_id
        ),
    )

    assert approve.status_code == 403


async def test_critical_never_auto(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "critical-never-auto")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(db, negotiation, claims=[{"type": "contract_change"}])
    admin_headers = auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id)
    await client.put(
        "/policy",
        headers=admin_headers,
        json={"auto_send_low_risk": True, "medium_requires_approval": False},
    )

    response = await _submit(client, negotiation, tenant, auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["risk_tier"] == "critical"
    assert body["status"] == "pending"


async def test_reject_returns_to_draft_with_reason(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "reject-draft")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=[{"type": "price_ask", "reference_price": "52", "payment_terms_days": 30}],
    )

    submitted = await _submit(client, negotiation, tenant, auth_headers)
    assert submitted.status_code == 200
    body = submitted.json()
    assert body["status"] == "pending"

    reject = await client.post(
        f"/approvals/{body['id']}/reject",
        headers=auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id),
        json={"reason": "Concession too aggressive for this quarter"},
    )

    assert reject.status_code == 200
    reject_body = reject.json()
    assert reject_body["status"] == "rejected"
    assert reject_body["reason"] == "Concession too aggressive for this quarter"
    assert await _negotiation_state(db, tenant, negotiation.id) == NegotiationState.ASK_DRAFTED


async def test_reject_requires_reason(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "reject-reason-required")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=[{"type": "price_ask", "reference_price": "52", "payment_terms_days": 30}],
    )

    submitted = await _submit(client, negotiation, tenant, auth_headers)
    body = submitted.json()

    reject = await client.post(
        f"/approvals/{body['id']}/reject",
        headers=auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id),
        json={"reason": ""},
    )

    assert reject.status_code == 422


async def test_blocked_draft_cannot_submit_409(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "blocked-409")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    # No claim accounts for 0.61, so a real recheck blocks this -- submit must
    # never trust a stale, pre-set firewall_result instead of recomputing it.
    await _draft_message(
        db,
        negotiation,
        body="We also expect an extra 0.61 discount.",
        claims=[],
        firewall_result={"ok": False},
    )

    response = await _submit(client, negotiation, tenant, auth_headers)

    assert response.status_code == 409
    assert response.json()["type"] == "draft_blocked"


async def test_policy_and_risk_stored_on_approval(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "policy-risk-stored")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id, supplier_score=None)
    await _draft_message(
        db,
        negotiation,
        claims=[{"type": "price_ask", "reference_price": "52", "payment_terms_days": 30}],
    )

    response = await _submit(client, negotiation, tenant, auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["policy_result"]["ok"] is False
    violation_codes = {violation["code"] for violation in body["policy_result"]["violations"]}
    assert "supplier_score_unknown" in violation_codes
    assert body["why_this_tier"] == ["ordinary_price_delivery_or_terms_ask"]
    # A policy violation forces a human decision even though medium's default
    # setting alone would not have required one.
    assert body["status"] == "pending"

    approval = await _approval_row(db, tenant, UUID(body["id"]))
    assert approval.policy_result["ok"] is False
    assert approval.risk_assessment["tier"] == "medium"


async def test_audit_rows_for_request_and_decision(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "audit-rows")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=[{"type": "price_ask", "reference_price": "52", "payment_terms_days": 30}],
    )

    submitted = await _submit(client, negotiation, tenant, auth_headers)
    approval_id = UUID(submitted.json()["id"])

    approve = await client.post(
        f"/approvals/{approval_id}/approve",
        headers=auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id),
    )
    assert approve.status_code == 200

    async with with_tenant(db, tenant.id):
        rows = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.entity_type == "approval",
                    AuditLog.entity_id == approval_id,
                )
            )
        ).all()

    actions = [row.action for row in rows]
    assert "approval.requested" in actions
    assert "approval.decided" in actions


async def test_approve_stores_optional_note(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "approve-note")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=[{"type": "price_ask", "reference_price": "52", "payment_terms_days": 30}],
    )

    submitted = await _submit(client, negotiation, tenant, auth_headers)
    approval_id = submitted.json()["id"]

    approve = await client.post(
        f"/approvals/{approval_id}/approve",
        headers=auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id),
        json={"note": "Matches last quarter's terms"},
    )

    assert approve.status_code == 200
    body = approve.json()
    assert body["status"] == "approved"
    assert body["reason"] == "Matches last quarter's terms"


async def test_approve_without_a_note_leaves_reason_blank(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "approve-no-note")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=[{"type": "price_ask", "reference_price": "52", "payment_terms_days": 30}],
    )

    submitted = await _submit(client, negotiation, tenant, auth_headers)
    approval_id = submitted.json()["id"]

    approve = await client.post(
        f"/approvals/{approval_id}/approve",
        headers=auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id),
    )

    assert approve.status_code == 200
    body = approve.json()
    assert body["status"] == "approved"
    assert body["reason"] == ""
