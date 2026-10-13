"""The typed send tool: preconditions, idempotency, mark-sent, audit (#256)."""

import ast
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal
from uuid import uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.approval import Approval, ApprovalStatus
from app.models.audit import AuditLog
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState, RiskTier
from app.models.price_observation import PriceObservation, SourceType
from app.models.savings import SavingsEvent, SavingsStage
from app.models.send_attempt import SendAttempt
from app.models.supplier import Supplier, SupplierContact
from app.models.tenant import AppUser, Tenant
from app.models.tenant_settings import TenantSettings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

BASELINE_PRICE = Decimal("0.52")
QUANTITY = Decimal("120000")
TARGET_PRICE = Decimal("0.455")
WALK_AWAY_PRICE = Decimal("0.475")
REFERENCE_PRICE = Decimal("0.488")
ASK_BODY = "We would like to propose 0.455 per unit."
TARGET_CLAIM = {"id": str(uuid4()), "text": "0.455 per unit", "number": "0.455", "kind": "target"}


async def _fixture(  # noqa: PLR0913 -- every keyword isolates one precondition under test
    db: AsyncSession,
    label: str,
    *,
    state: NegotiationState = NegotiationState.WAITING_APPROVAL,
    firewall_ok: bool = True,
    approval_status: ApprovalStatus | None = ApprovalStatus.APPROVED,
    risk_tier: RiskTier = RiskTier.LOW,
    autonomy_level: int = 1,
    with_savings_event: bool = True,
    round_: int = 1,
    body: str = ASK_BODY,
) -> tuple[Tenant, Negotiation, NegotiationMessage, Approval | None]:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(name=f"Send {label} {suffix}", auth_org_id=f"send-{label}-{suffix}")
    user = AppUser(
        auth_user_id=f"send-user-{label}-{suffix}", email=f"{label}-{suffix}@example.test"
    )
    db.add_all([tenant, user])
    await db.flush()
    await db.commit()

    async with with_tenant(db, tenant.id):
        settings = TenantSettings.new(tenant.id)
        settings.autonomy_level = autonomy_level
        db.add(settings)

        supplier = Supplier.new(
            tenant_id=tenant.id, name="Acme Supply", normalized_name=f"acme-{suffix}"
        )
        item = CanonicalItem.new(tenant_id=tenant.id, name="Widget", base_unit="each")
        db.add_all([supplier, item])
        await db.flush()

        contact = SupplierContact.new(
            tenant_id=tenant.id, supplier_id=supplier.id, email="buyer@acme-supply.test"
        )
        db.add(contact)

        baseline_observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=datetime.now(UTC),
            quoted_price=BASELINE_PRICE,
            quoted_unit="each",
            currency="USD",
        )
        db.add(baseline_observation)
        await db.flush()

        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,
            currency="USD",
            state=state,
            round=round_,
            target_price=TARGET_PRICE,
            walk_away_price=WALK_AWAY_PRICE,
            reference_price=REFERENCE_PRICE,
            baseline_price=BASELINE_PRICE,
        )
        db.add(negotiation)
        await db.flush()

        message = NegotiationMessage.new(
            tenant_id=tenant.id,
            negotiation_id=negotiation.id,
            round=round_,
            direction="out",
            status="approved",
            body=body,
            # Send reruns the firewall: only a claimed target clears it, so an
            # unclaimed 0.455 is what makes a message fail it.
            claims=[TARGET_CLAIM] if firewall_ok else [],
            firewall_result={"ok": firewall_ok},
        )
        db.add(message)
        await db.flush()

        approval: Approval | None = None
        if approval_status is not None:
            approval = Approval.new(
                tenant_id=tenant.id,
                subject_type="negotiation_message",
                subject_id=message.id,
                risk_tier=risk_tier,
                requested_by=user.id,
                reason="ordinary ask",
                status=approval_status,
                decided_by=user.id if approval_status != ApprovalStatus.PENDING else None,
                decided_at=datetime.now(UTC) if approval_status != ApprovalStatus.PENDING else None,
            )
            db.add(approval)

        if with_savings_event:
            savings_event = SavingsEvent.new(
                tenant_id=tenant.id,
                canonical_item_id=item.id,
                supplier_id=supplier.id,
                negotiation_id=negotiation.id,
                baseline_price=BASELINE_PRICE,
                baseline_source="invoice",
                baseline_observation_id=baseline_observation.id,
                baseline_date=datetime.now(UTC).date(),
                target_price=TARGET_PRICE,
                quantity=QUANTITY,
                currency="USD",
                identified_savings=Decimal("9000.00"),
                identified_at=datetime.now(UTC),
                status=SavingsStage.IDENTIFIED,
            )
            db.add(savings_event)

        await db.flush()

    return tenant, negotiation, message, approval


def _headers(
    tenant: Tenant,
    auth_headers: Callable[..., dict[str, str]],
    *,
    label: str,
    role: Literal["admin", "buyer"] = "buyer",
) -> dict[str, str]:
    return auth_headers(
        tenant.id,
        role,
        user_id=f"send-user-{label}",
        org_id=tenant.auth_org_id,
    )


async def _send_attempt_rows(
    db: AsyncSession, tenant: Tenant, negotiation: Negotiation
) -> list[SendAttempt]:
    async with with_tenant(db, tenant.id):
        rows = (
            await db.scalars(
                select(SendAttempt).where(
                    SendAttempt.idempotency_key == f"send:{negotiation.id}:{negotiation.round}"
                )
            )
        ).all()
    return list(rows)


async def _assert_precondition_409(  # noqa: PLR0913 -- test helper threads every case field
    client: httpx.AsyncClient,
    tenant: Tenant,
    negotiation: Negotiation,
    auth_headers: Callable[..., dict[str, str]],
    *,
    label: str,
    expected_type: str,
) -> None:
    headers = _headers(tenant, auth_headers, label=label)
    response = await client.post(f"/negotiations/{negotiation.id}/send", headers=headers)
    assert response.status_code == 409, (label, response.text)
    assert response.json()["type"] == expected_type


@pytest.mark.gate
async def test_preconditions_each_409_type(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, _message, _approval = await _fixture(db, "firewall", firewall_ok=False)
    await _assert_precondition_409(
        client, tenant, negotiation, auth_headers, label="firewall", expected_type="firewall_not_ok"
    )

    tenant, negotiation, _message, _approval = await _fixture(
        db, "approval", approval_status=ApprovalStatus.PENDING
    )
    await _assert_precondition_409(
        client,
        tenant,
        negotiation,
        auth_headers,
        label="approval",
        expected_type="approval_missing_or_pending",
    )

    tenant, negotiation, _message, _approval = await _fixture(
        db, "state", state=NegotiationState.ASK_DRAFTED
    )
    await _assert_precondition_409(
        client, tenant, negotiation, auth_headers, label="state", expected_type="state_not_sendable"
    )

    tenant, negotiation, _message, _approval = await _fixture(db, "autonomy", autonomy_level=0)
    await _assert_precondition_409(
        client,
        tenant,
        negotiation,
        auth_headers,
        label="autonomy",
        expected_type="autonomy_level_forbids",
    )


@pytest.mark.gate
async def test_send_rechecks_do_not_cite_after_approval(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """A supplier made do-not-cite after approval blocks send despite the stored ok (#643)."""

    tenant, negotiation, message, _approval = await _fixture(
        db, "dnc", body=f"Northwind is cheaper. {ASK_BODY}"
    )
    message_id = message.id
    async with with_tenant(db, tenant.id):
        db.add(
            Supplier.new(
                tenant_id=tenant.id,
                name="Northwind Foods",
                normalized_name=f"northwind-{uuid4().hex[:10]}",
                do_not_cite=True,
            )
        )

    response = await client.post(
        f"/negotiations/{negotiation.id}/send", headers=_headers(tenant, auth_headers, label="dnc")
    )

    assert response.status_code == 409, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "firewall_not_ok"
    blocked = [c for c in response.json()["extensions"]["claims"] if c["status"] != "ok"]
    assert [(c["reason"], c["text"]) for c in blocked] == [("do-not-cite supplier", "Northwind")]
    assert await _send_attempt_rows(db, tenant, negotiation) == []
    async with with_tenant(db, tenant.id):
        refreshed = await db.get(NegotiationMessage, message_id, populate_existing=True)
        refusals = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.entity_id == message_id,
                    AuditLog.action == "negotiation_message.send_refused",
                )
            )
        ).all()
    # Send only checks: the approved message is not turned into an editable draft.
    assert refreshed is not None
    assert refreshed.status == "approved"
    assert [row.after["type"] for row in refusals if row.after] == ["firewall_not_ok"]


async def test_level_1_returns_mailto_and_mark_sent_transitions(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, message, _approval = await _fixture(db, "level1", autonomy_level=1)
    headers = _headers(tenant, auth_headers, label="level1")

    send_response = await client.post(f"/negotiations/{negotiation.id}/send", headers=headers)
    assert send_response.status_code == 200, send_response.text
    body = send_response.json()
    assert body["mode"] == "mailto"
    assert body["mailto"].startswith("mailto:")
    assert str(negotiation.id) in body["mailto"]

    async with with_tenant(db, tenant.id):
        refreshed = await db.get(NegotiationMessage, message.id)
    assert refreshed is not None
    assert refreshed.status == "awaiting_manual_send"

    mark_sent_response = await client.post(
        f"/negotiations/{negotiation.id}/mark-sent",
        json={"external_message_id": "supplier-mail-1"},
        headers=headers,
    )
    assert mark_sent_response.status_code == 200, mark_sent_response.text
    mark_sent_body = mark_sent_response.json()
    assert mark_sent_body["state"] == NegotiationState.SENT.value
    assert mark_sent_body["message_status"] == "sent"
    assert mark_sent_body["sent_at"] is not None

    async with with_tenant(db, tenant.id):
        updated_negotiation = await db.get(Negotiation, negotiation.id)
        updated_message = await db.get(NegotiationMessage, message.id)
        savings_event = await db.scalar(
            select(SavingsEvent).where(SavingsEvent.negotiation_id == negotiation.id)
        )
    assert updated_negotiation is not None
    assert updated_negotiation.state == NegotiationState.SENT.value
    assert updated_message is not None
    assert updated_message.status == "sent"
    assert updated_message.sent_at is not None
    assert updated_message.message_id == "supplier-mail-1"
    assert savings_event is not None
    assert savings_event.status == SavingsStage.ASKED.value


async def test_send_reads_the_latest_approval(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """An ask rejected and then approved on resubmission sends on the newer approval."""

    tenant, negotiation, message, rejected = await _fixture(
        db, "resubmit", approval_status=ApprovalStatus.REJECTED
    )
    assert rejected is not None
    async with with_tenant(db, tenant.id):
        db.add(
            Approval.new(
                tenant_id=tenant.id,
                subject_type="negotiation_message",
                subject_id=message.id,
                risk_tier=RiskTier.LOW,
                requested_by=rejected.requested_by,
                reason="resubmitted ask",
                status=ApprovalStatus.APPROVED,
                decided_by=rejected.requested_by,
                decided_at=datetime.now(UTC),
            )
        )
        await db.flush()

    response = await client.post(
        f"/negotiations/{negotiation.id}/send",
        headers=_headers(tenant, auth_headers, label="resubmit"),
    )

    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "mailto"


async def test_level_2_medium_still_mailto(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, _message, _approval = await _fixture(
        db, "level2", autonomy_level=2, risk_tier=RiskTier.MEDIUM
    )
    headers = _headers(tenant, auth_headers, label="level2")

    response = await client.post(f"/negotiations/{negotiation.id}/send", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "mailto"


@pytest.mark.gate
async def test_duplicate_call_same_key_no_second_send(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, message, _approval = await _fixture(db, "dup")
    headers = _headers(tenant, auth_headers, label="dup")

    first = await client.post(f"/negotiations/{negotiation.id}/send", headers=headers)
    second = await client.post(f"/negotiations/{negotiation.id}/send", headers=headers)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json() == second.json()

    rows = await _send_attempt_rows(db, tenant, negotiation)
    assert len(rows) == 1

    async with with_tenant(db, tenant.id):
        audit_rows = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.entity_type == "negotiation_message",
                    AuditLog.entity_id == message.id,
                    AuditLog.action == "negotiation_message.send",
                )
            )
        ).all()
    assert len(audit_rows) == 1


@pytest.mark.gate
async def test_audit_and_send_attempt_rows(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, message, _approval = await _fixture(db, "audit")
    headers = _headers(tenant, auth_headers, label="audit")

    await client.post(f"/negotiations/{negotiation.id}/send", headers=headers)
    await client.post(
        f"/negotiations/{negotiation.id}/mark-sent",
        json={"external_message_id": "supplier-mail-2"},
        headers=headers,
    )

    rows = await _send_attempt_rows(db, tenant, negotiation)
    assert len(rows) == 1
    attempt = rows[0]
    assert attempt.message_id == message.id
    assert attempt.mode == "mailto"
    assert attempt.status == "sent"
    assert attempt.external_id == "supplier-mail-2"
    assert attempt.idempotency_key == f"send:{negotiation.id}:{negotiation.round}"

    async with with_tenant(db, tenant.id):
        sent_rows = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.entity_type == "negotiation_message",
                    AuditLog.entity_id == message.id,
                    AuditLog.action == "message.sent",
                )
            )
        ).all()
    assert len(sent_rows) == 1
    assert sent_rows[0].after is not None
    assert sent_rows[0].after["mode"] == "mailto"


def test_only_send_tool_imports_a_send_function() -> None:
    """Only app/tools/send.py may import a mail send function (boundaries.py SEND_ALLOWED)."""

    app_root = Path(__file__).parents[2] / "app"
    allowed = app_root / "tools" / "send.py"
    offenders: list[str] = []

    for path in app_root.rglob("*.py"):
        if path == allowed:
            continue
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
                if any(name.endswith("send_mail") for name in names):
                    offenders.append(f"{path}:{node.lineno}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
                if any(name.endswith("send_mail") for name in names):
                    offenders.append(f"{path}:{node.lineno}")

    assert offenders == []


COVERS = [
    "POST /negotiations/{negotiation_id}/mark-sent",
    "POST /negotiations/{negotiation_id}/send",
]
