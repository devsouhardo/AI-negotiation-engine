"""Approval engine: submit routing per risk tier, approve/reject, role checks."""

import importlib
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from app.ai import draft_ask as draft_ask_ai
from app.ai.prompts.schemas import Claim as DraftClaim
from app.ai.prompts.schemas import Draft
from app.ai.provider import Provider, Result, Tier
from app.db.tenant import with_tenant
from app.models.approval import Approval
from app.models.audit import AuditLog
from app.models.evidence import EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.opportunity import Opportunity, OpportunityConfidence, OpportunityKind
from app.models.price_observation import PriceObservation, SourceType
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.services import evidence as evidence_service
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.drafting import post_draft


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(name=f"Approvals {label} {suffix}", auth_org_id=f"appr-{label}-{suffix}")
    db.add(tenant)
    await db.flush()
    return tenant


def _price_claims(reference_price: str, target_price: str = "50") -> list[object]:
    """Claims in the persisted rules-layer shape produced by ``draft_ask``."""

    return [
        {"kind": "present", "number": reference_price},
        {"kind": "target", "number": target_price},
    ]


async def _real_pipeline_negotiation(
    db: AsyncSession,
    tenant: Tenant,
    owner_user_id: UUID,
    *,
    quoted_price: Decimal,
    target_price: Decimal,
) -> tuple[Negotiation, UUID]:
    """Create the opportunity/evidence chain consumed by the real draft path."""

    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id, name="Acme Supply", normalized_name=f"acme-{uuid4().hex[:6]}"
        )
        supplier.score = Decimal("80")
        item = CanonicalItem.new(tenant_id=tenant.id, name="Widget", base_unit="each")
        db.add_all([supplier, item])
        await db.flush()

        opportunity = Opportunity.new(
            tenant_id=tenant.id,
            kind=OpportunityKind.CHEAPER_QUOTE,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            alternative_type="quote_line",
            alternative_id=uuid4(),
            confidence=OpportunityConfidence.PROBABLE,
            currency="USD",
            annual_volume=Decimal("1000"),
            dedupe_key=f"approval-{uuid4().hex}",
            last_scanned_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        db.add(opportunity)
        await db.flush()

        observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            source_type=SourceType.QUOTE,
            source_id=uuid4(),
            observed_at=datetime(2026, 1, 1, tzinfo=UTC),
            quoted_price=quoted_price,
            quoted_unit="each",
            currency="USD",
            tax_included=False,
        )
        db.add(observation)
        await db.flush()
        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=observation.id,
            quoted_text=f"{quoted_price} per unit",
        )
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.OPPORTUNITY,
            subject_id=opportunity.id,
            evidence_id=evidence.id,
            role=EvidenceRole.QUOTE,
        )

        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=owner_user_id,
            currency="USD",
            opportunity_id=opportunity.id,
            state=NegotiationState.TARGET_SET,
            target_price=target_price,
        )
        negotiation.reference_price = quoted_price
        db.add(negotiation)
        await db.flush()
    return negotiation, evidence.id


def _patch_draft_provider(
    monkeypatch: pytest.MonkeyPatch,
    *,
    quote_evidence_id: UUID,
    quoted_price: Decimal,
    target_price: Decimal,
) -> None:
    async def _fake_draft(  # noqa: PLR0913, PLR0917 -- mirrors the draft gateway signature
        provider: Provider,
        negotiation: Negotiation,
        evidence: object,
        target: Decimal,
        round: int,
        buyer_name: str,
        tenant_name: str,
        *,
        subject_id: UUID,
        tier: Tier = "pro",
        case: str | None = None,
    ) -> Result[Draft]:
        del provider, negotiation, evidence, target, round, buyer_name
        del tenant_name, subject_id, tier, case
        return Result(
            value=Draft(
                subject="Pricing proposal",
                body=(
                    f"Your quoted price is {quoted_price} per unit. "
                    f"Please meet our target of {target_price} per unit."
                ),
                claims=[
                    DraftClaim(
                        text=f"Your quoted price is {quoted_price} per unit",
                        evidence_id=f"E-{quote_evidence_id}",
                        number=str(quoted_price),
                        kind="quoted",
                    ),
                    DraftClaim(
                        text=f"our target of {target_price} per unit",
                        evidence_id="E-target",
                        number=str(target_price),
                        kind="target",
                    ),
                ],
            ),
            model="",
            input_tokens=0,
            output_tokens=0,
            cost_usd=None,
        )

    monkeypatch.setattr(draft_ask_ai, "draft", _fake_draft)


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
    reference_price: Decimal | None = Decimal("52"),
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
        # set_target stores the deterministic reference the tier is computed from (#627).
        negotiation.reference_price = reference_price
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
        claims=_price_claims("52"),
    )

    response = await _submit(client, negotiation, tenant, auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["risk_tier"] == "medium"
    assert body["status"] == "pending"
    assert await _negotiation_state(db, tenant, negotiation.id) == NegotiationState.WAITING_APPROVAL


@pytest.mark.gate
async def test_real_drafted_ask_above_concession_limit_requires_human(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant = await _tenant(db, "real-high-concession")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation, quote_evidence_id = await _real_pipeline_negotiation(
        db,
        tenant,
        owner_id,
        quoted_price=Decimal("100"),
        target_price=Decimal("80"),
    )
    _patch_draft_provider(
        monkeypatch,
        quote_evidence_id=quote_evidence_id,
        quoted_price=Decimal("100"),
        target_price=Decimal("80"),
    )
    admin_headers = auth_headers(
        tenant.id, "admin", user_id="policy-admin", org_id=tenant.auth_org_id
    )
    policy = await client.put(
        "/policy", headers=admin_headers, json={"max_concession_pct": "10.00"}
    )
    assert policy.status_code == 200

    headers = auth_headers(tenant.id, "buyer", user_id="draft-buyer", org_id=tenant.auth_org_id)
    draft = await post_draft(client, db, negotiation.id, headers=headers)
    assert draft.status_code == 200
    assert {claim["kind"] for claim in draft.json()["claims"]} == {"present", "target"}

    submitted = await client.post(f"/negotiations/{negotiation.id}/submit", headers=headers)

    assert submitted.status_code == 200
    body = submitted.json()
    assert body["risk_tier"] == "high"
    assert "concession_above_limit" in body["why_this_tier"]
    assert body["status"] == "pending"


async def test_real_in_policy_price_ask_is_medium(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant = await _tenant(db, "real-medium-price-ask")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation, quote_evidence_id = await _real_pipeline_negotiation(
        db,
        tenant,
        owner_id,
        quoted_price=Decimal("100"),
        target_price=Decimal("95"),
    )
    _patch_draft_provider(
        monkeypatch,
        quote_evidence_id=quote_evidence_id,
        quoted_price=Decimal("100"),
        target_price=Decimal("95"),
    )

    headers = auth_headers(tenant.id, "buyer", user_id="draft-buyer", org_id=tenant.auth_org_id)
    draft = await post_draft(client, db, negotiation.id, headers=headers)
    assert draft.status_code == 200

    submitted = await client.post(f"/negotiations/{negotiation.id}/submit", headers=headers)

    assert submitted.status_code == 200
    body = submitted.json()
    assert body["risk_tier"] == "medium"
    assert body["risk_tier"] != "low"
    assert body["status"] == "pending"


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
        claims=_price_claims("52"),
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


@pytest.mark.asyncio
async def test_tier_uses_negotiation_reference_price_not_claims(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """A draft citing the tax-inclusive 0.55 first must not make a 6.8% concession high (#627)."""

    tenant = await _tenant(db, "tier-reference")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(
        db,
        tenant,
        owner_id,
        target_price=Decimal("0.455"),
        reference_price=Decimal("0.488333"),
    )
    await _draft_message(db, negotiation, claims=_price_claims("0.55", target_price="0.455"))

    submitted = await _submit(client, negotiation, tenant, auth_headers)

    assert submitted.json()["risk_tier"] == "medium"


@pytest.mark.gate
async def test_high_requires_admin_buyer_403(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "high-buyer-403")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id, reference_price=Decimal("100"))
    await _draft_message(
        db,
        negotiation,
        claims=_price_claims("100"),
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


@pytest.mark.gate
async def test_requester_cannot_approve_own_high(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "high-self")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id, reference_price=Decimal("100"))
    await _draft_message(
        db,
        negotiation,
        claims=_price_claims("100"),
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


@pytest.mark.gate
async def test_high_never_auto_even_when_policy_allows(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "critical-never-auto")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id, reference_price=Decimal("100"))
    await _draft_message(db, negotiation, claims=_price_claims("100"))
    admin_headers = auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id)
    await client.put(
        "/policy",
        headers=admin_headers,
        json={"auto_send_low_risk": True, "medium_requires_approval": False},
    )

    response = await _submit(client, negotiation, tenant, auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["risk_tier"] == "high"
    assert body["status"] == "pending"


@pytest.mark.gate
async def test_reject_returns_to_draft_with_reason(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "reject-draft")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=_price_claims("52"),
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


@pytest.mark.parametrize("reason", ["", "   "], ids=["empty", "blank"])
async def test_reject_requires_reason(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    reason: str,
) -> None:
    tenant = await _tenant(db, "reject-reason-required")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=_price_claims("52"),
    )

    submitted = await _submit(client, negotiation, tenant, auth_headers)
    body = submitted.json()

    reject = await client.post(
        f"/approvals/{body['id']}/reject",
        headers=auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id),
        json={"reason": reason},
    )

    assert reject.status_code == 422


@pytest.mark.gate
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
        claims=_price_claims("52"),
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


@pytest.mark.gate
async def test_audit_rows_for_request_and_decision(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "audit-rows")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(
        db,
        negotiation,
        claims=_price_claims("52"),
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
        claims=_price_claims("52"),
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
        claims=_price_claims("52"),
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


async def test_cannot_approve_for_closed_negotiation(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "approve-closed")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(db, negotiation, claims=_price_claims("52"))
    submitted = await _submit(client, negotiation, tenant, auth_headers)
    approval_id = submitted.json()["id"]
    # A pending row left on a negotiation closed before close cancelled them (#647).
    async with with_tenant(db, tenant.id):
        row = await db.get(Negotiation, negotiation.id)
        assert row is not None
        row.state = NegotiationState.CLOSED.value
        await db.flush()

    admin = auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id)
    approve = await client.post(f"/approvals/{approval_id}/approve", headers=admin)
    reject = await client.post(
        f"/approvals/{approval_id}/reject", headers=admin, json={"reason": "too late"}
    )

    assert approve.status_code == 409
    assert approve.json()["type"] == "negotiation_closed"
    assert reject.status_code == 409
    assert reject.json()["type"] == "negotiation_closed"


async def test_migration_cancels_pending_on_closed_negotiations(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    migration = importlib.import_module(
        "app.migrations.versions.20261007_0647_cancel_approvals_on_close"
    )
    tenant = await _tenant(db, "backfill-cancel")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(db, negotiation, claims=_price_claims("52"))
    approval_id = UUID((await _submit(client, negotiation, tenant, auth_headers)).json()["id"])
    monkeypatch.setenv("ALLOW_UNSCOPED", "1")
    await db.execute(
        text("UPDATE negotiation SET state = 'CLOSED' WHERE id = :id"), {"id": negotiation.id}
    )

    await db.execute(text(migration._CANCEL_ON_CLOSED))

    status = await db.scalar(
        text("SELECT status FROM approval WHERE id = :id"), {"id": approval_id}
    )
    assert status == "cancelled"


async def test_summary_keeps_approved_price_after_counter_accept(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "summary-snapshot")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    message = await _draft_message(db, negotiation, claims=_price_claims("52"))
    submitted = await _submit(client, negotiation, tenant, auth_headers)
    approval_id = submitted.json()["id"]
    admin = auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id)
    approved = await client.post(f"/approvals/{approval_id}/approve", headers=admin)
    assert approved.json()["subject_summary"] == "Acme Supply, Widget, 50.000 USD"
    # accept_counter overwrites the live target with the counter price.
    async with with_tenant(db, tenant.id):
        row = await db.get(Negotiation, negotiation.id)
        assert row is not None
        row.target_price = Decimal("51.25")
        await db.flush()

    after = await client.get(f"/approvals/{approval_id}", headers=admin)

    assert after.json()["subject_summary"] == "Acme Supply, Widget, 50.000 USD"
    stored = await _approval_row(db, tenant, UUID(approval_id))
    assert stored.subject_snapshot == {
        "message_id": str(message.id),
        "supplier_id": str(negotiation.supplier_id),
        "canonical_item_id": str(negotiation.canonical_item_id),
        "target_price": "50.000000",
        "currency": "USD",
    }


async def test_migration_backfills_snapshot_from_the_message_ask(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    migration = importlib.import_module(
        "app.migrations.versions.20261007_0633_approval_subject_snapshot"
    )
    tenant = await _tenant(db, "backfill-snapshot")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(db, negotiation, claims=_price_claims("52"))
    approval_id = UUID((await _submit(client, negotiation, tenant, auth_headers)).json()["id"])
    monkeypatch.setenv("ALLOW_UNSCOPED", "1")
    # A pre-#633 row whose negotiation has since accepted a 51.25 counter.
    await db.execute(
        text("UPDATE approval SET subject_snapshot = '{}'::jsonb WHERE id = :id"),
        {"id": approval_id},
    )
    await db.execute(
        text("UPDATE negotiation SET target_price = 51.25 WHERE id = :id"), {"id": negotiation.id}
    )

    await db.execute(text(migration._BACKFILL))

    snapshot = await db.scalar(
        text("SELECT subject_snapshot FROM approval WHERE id = :id"), {"id": approval_id}
    )
    assert snapshot["target_price"] == "50.000000"
    assert snapshot["currency"] == "USD"
    assert snapshot["supplier_id"] == str(negotiation.supplier_id)


async def test_submit_sets_negotiation_risk_tier(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "negotiation-tier")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id, reference_price=Decimal("100"))
    assert negotiation.risk_tier is None
    await _draft_message(db, negotiation, claims=_price_claims("100"))
    tenant_id, negotiation_id = tenant.id, negotiation.id

    async def stored_tier() -> str | None:
        async with with_tenant(db, tenant_id):
            row = await db.get(Negotiation, negotiation_id, populate_existing=True)
        assert row is not None
        return row.risk_tier

    submitted = await _submit(client, negotiation, tenant, auth_headers)
    assert submitted.json()["risk_tier"] == "high"
    assert await stored_tier() == "high"

    # Rejected, then resubmitted against a reference the 50 target is within policy of.
    rejected = await client.post(
        f"/approvals/{submitted.json()['id']}/reject",
        headers=auth_headers(tenant_id, "admin", user_id="admin1", org_id=tenant.auth_org_id),
        json={"reason": "Reference was wrong"},
    )
    assert rejected.status_code == 200
    async with with_tenant(db, tenant_id):
        row = await db.get(Negotiation, negotiation_id)
        assert row is not None
        row.reference_price = Decimal("52")
        await db.flush()
    resubmitted = await _submit(client, negotiation, tenant, auth_headers)
    assert resubmitted.json()["risk_tier"] == "medium"
    assert await stored_tier() == "medium"

    async with with_tenant(db, tenant_id):
        audits = (
            await db.scalars(
                select(AuditLog)
                .where(
                    AuditLog.entity_id == negotiation_id,
                    AuditLog.action == "negotiation.risk_tier",
                )
                .order_by(AuditLog.created_at, AuditLog.id)
            )
        ).all()
    assert [(row.before or {}).get("risk_tier") for row in audits] == [None, "high"]
    assert [(row.after or {}).get("risk_tier") for row in audits] == ["high", "medium"]


async def test_migration_backfills_negotiation_risk_tier(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    migration = importlib.import_module(
        "app.migrations.versions.20261007_0634_negotiation_risk_tier"
    )
    tenant = await _tenant(db, "backfill-tier")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id, reference_price=Decimal("100"))
    await _draft_message(db, negotiation, claims=_price_claims("100"))
    await _submit(client, negotiation, tenant, auth_headers)
    monkeypatch.setenv("ALLOW_UNSCOPED", "1")
    # The state a pre-#634 submit left behind.
    await db.execute(
        text("UPDATE negotiation SET risk_tier = NULL WHERE id = :id"), {"id": negotiation.id}
    )

    await db.execute(text(migration._BACKFILL))

    tier = await db.scalar(
        text("SELECT risk_tier FROM negotiation WHERE id = :id"), {"id": negotiation.id}
    )
    assert tier == "high"


async def test_approval_carries_requester_and_decider_names(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """The queue shows people, not app_user ids that never match auth member ids (#621)."""
    tenant = await _tenant(db, "approval-names")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(db, negotiation, claims=_price_claims("52"))

    submitted = await _submit(client, negotiation, tenant, auth_headers)
    assert submitted.status_code == 200
    body = submitted.json()
    assert body["requested_by_name"] == "Test User"
    assert body["decided_by_name"] is None

    reject = await client.post(
        f"/approvals/{body['id']}/reject",
        headers=auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id),
        json={"reason": "Not this quarter"},
    )
    assert reject.status_code == 200
    assert reject.json()["decided_by_name"] == "Test User"

    listed = await client.get(
        "/approvals",
        headers=auth_headers(tenant.id, "buyer", user_id="requester", org_id=tenant.auth_org_id),
    )
    assert listed.json()[0]["requested_by_name"] == "Test User"


async def test_edit_target_withdraws_the_pending_ask_and_reopens_the_target_step(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """Edit target in the approval bar (#799): the ask's approval is withdrawn, not decided."""

    tenant = await _tenant(db, "edit-target")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    message = await _draft_message(db, negotiation, claims=_price_claims("52"))
    approval_id = UUID((await _submit(client, negotiation, tenant, auth_headers)).json()["id"])
    admin = auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id)

    response = await client.post(
        f"/negotiations/{negotiation.id}/target",
        headers=admin,
        json={"target_price": "49", "walk_away_price": "51"},
    )

    assert response.status_code == 200
    assert response.json()["state"] == NegotiationState.TARGET_SET.value
    assert Decimal(response.json()["target_price"]) == Decimal("49")
    withdrawn = await _approval_row(db, tenant, approval_id)
    assert withdrawn.status == "cancelled"
    assert withdrawn.subject_id == message.id
    async with with_tenant(db, tenant.id):
        actions = [
            row.action
            for row in (
                await db.scalars(select(AuditLog).where(AuditLog.entity_id == approval_id))
            ).all()
        ]
        events = [
            (row.after or {}).get("event")
            for row in (
                await db.scalars(
                    select(AuditLog).where(
                        AuditLog.entity_id == negotiation.id,
                        AuditLog.action == "negotiation.transition",
                    )
                )
            ).all()
        ]
    assert "approval.withdrawn" in actions
    assert "edit_target" in events


async def test_edit_target_refuses_an_ask_already_approved(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "edit-target-decided")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation = await _negotiation(db, tenant, owner_id)
    await _draft_message(db, negotiation, claims=_price_claims("52"))
    approval_id = (await _submit(client, negotiation, tenant, auth_headers)).json()["id"]
    admin = auth_headers(tenant.id, "admin", user_id="admin1", org_id=tenant.auth_org_id)
    await client.post(f"/approvals/{approval_id}/approve", headers=admin)

    response = await client.post(
        f"/negotiations/{negotiation.id}/target",
        headers=admin,
        json={"target_price": "49", "walk_away_price": "51"},
    )

    assert response.status_code == 409
    assert response.json()["type"] == "approval_not_pending"


COVERS = [
    "GET /approvals",
    "GET /me",
    "POST /approvals/{approval_id}/approve",
    "POST /approvals/{approval_id}/reject",
    "POST /negotiations/{negotiation_id}/submit",
    "POST /negotiations/{negotiation_id}/target",
    "PUT /policy",
]
