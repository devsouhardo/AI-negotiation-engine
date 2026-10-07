"""Closing a negotiation: won records agreed savings, lost cancels the event."""

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import uuid4

import httpx
from app.db.tenant import with_tenant
from app.models.approval import Approval, ApprovalStatus
from app.models.audit import AuditLog
from app.models.document import Document
from app.models.evidence import EvidenceRole
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState, RiskTier
from app.models.opportunity import (
    Opportunity,
    OpportunityConfidence,
    OpportunityKind,
    OpportunityStatus,
)
from app.models.price_observation import PriceObservation, SourceType
from app.models.savings import SavingsEvent, SavingsStage
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.services import evidence as evidence_service
from app.services import savings_analytics
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

BASELINE_PRICE = Decimal("0.52")
QUANTITY = Decimal("120000")
TARGET_PRICE = Decimal("0.455")
WALK_AWAY_PRICE = Decimal("0.475")
REFERENCE_PRICE = Decimal("0.488")


async def _fixture(
    db: AsyncSession,
    label: str,
    *,
    state: NegotiationState = NegotiationState.ACCEPT,
    with_opportunity: bool = False,
    identified_savings: Decimal | None = Decimal("9000.00"),
) -> tuple[Tenant, Negotiation, SavingsEvent, NegotiationMessage, Approval, Opportunity | None]:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(
        name=f"Close {label} {suffix}",
        auth_org_id=f"close-{label}-{suffix}",
    )
    user = AppUser(
        auth_user_id=f"close-user-{label}-{suffix}",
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
        item = CanonicalItem.new(
            tenant_id=tenant.id,
            name="Nitrile gloves, medium",
            base_unit="each",
        )
        db.add_all([supplier, item])
        await db.flush()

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

        opportunity: Opportunity | None = None
        if with_opportunity:
            opportunity = Opportunity.new(
                tenant_id=tenant.id,
                kind=OpportunityKind.CHEAPER_QUOTE,
                supplier_id=supplier.id,
                canonical_item_id=item.id,
                baseline_observation_id=baseline_observation.id,
                alternative_type="price_observation",
                alternative_id=baseline_observation.id,
                confidence=OpportunityConfidence.VERIFIED,
                currency="USD",
                annual_volume=QUANTITY,
                dedupe_key=f"close-{label}-{suffix}",
                last_scanned_at=datetime.now(UTC),
                status=OpportunityStatus.NEGOTIATING,
            )
            db.add(opportunity)
            await db.flush()

        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,
            currency="USD",
            state=state,
            round=1,
            target_price=TARGET_PRICE,
            walk_away_price=WALK_AWAY_PRICE,
            reference_price=REFERENCE_PRICE,
            baseline_price=BASELINE_PRICE,
            opportunity_id=None if opportunity is None else opportunity.id,
        )
        db.add(negotiation)
        await db.flush()

        sent_message = NegotiationMessage.new(
            tenant_id=tenant.id,
            negotiation_id=negotiation.id,
            round=1,
            direction="out",
            status="sent",
            body="We can do 0.455 DAP.",
            sent_at=datetime.now(UTC),
        )
        db.add(sent_message)
        await db.flush()

        approval = Approval.new(
            tenant_id=tenant.id,
            subject_type="negotiation_message",
            subject_id=sent_message.id,
            risk_tier=RiskTier.LOW,
            requested_by=user.id,
            reason="ordinary ask",
            status=ApprovalStatus.APPROVED,
            decided_by=user.id,
            decided_at=datetime.now(UTC),
        )
        db.add(approval)
        await db.flush()

        savings_event = SavingsEvent.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            negotiation_id=negotiation.id,
            opportunity_id=None if opportunity is None else opportunity.id,
            baseline_price=BASELINE_PRICE,
            baseline_source="invoice",
            baseline_observation_id=baseline_observation.id,
            baseline_date=datetime.now(UTC).date(),
            target_price=TARGET_PRICE,
            quantity=QUANTITY,
            currency="USD",
            identified_savings=identified_savings,
            identified_at=datetime.now(UTC),
            asked_at=datetime.now(UTC),
            status=SavingsStage.ASKED,
        )
        db.add(savings_event)
        await db.flush()

    return tenant, negotiation, savings_event, sent_message, approval, opportunity


async def _inbound(
    db: AsyncSession,
    negotiation: Negotiation,
    *,
    classification: dict[str, object],
) -> NegotiationMessage:
    async with with_tenant(db, negotiation.tenant_id):
        message = NegotiationMessage.new(
            tenant_id=negotiation.tenant_id,
            negotiation_id=negotiation.id,
            round=negotiation.round,
            direction="in",
            status="received",
            body="Supplier reply",
            classification=classification,
        )
        db.add(message)
        await db.flush()
    return message


async def _document(db: AsyncSession, tenant: Tenant) -> Document:
    async with with_tenant(db, tenant.id):
        document = Document.new(
            tenant.id,
            storage_key=f"tenants/{tenant.id}/uploads/{uuid4()}.pdf",
            filename="confirmation.pdf",
            mime="application/pdf",
            size=100,
            sha256=uuid4().hex,
            source="upload",
            kind="other",
            status="received",
        )
        db.add(document)
        await db.flush()
    return document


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


async def test_close_won_from_accept_message_sets_agreed_7800(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, savings_event, _, approval, _ = await _fixture(db, "accept")
    accept_message = await _inbound(
        db,
        negotiation,
        classification={
            "kind": "accept",
            "counter_price": "0.455",
            "quoted_span": "We accept 0.455 DAP",
        },
    )

    response = await client.post(
        f"/negotiations/{negotiation.id}/close",
        json={"outcome": "won", "confirmation_message_id": str(accept_message.id)},
        headers=_headers(tenant, auth_headers, user_id="close-buyer"),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "CLOSED"
    assert body["closed_outcome"] == "won"
    assert Decimal(body["agreed_price"]) == Decimal("0.455")
    assert Decimal(body["agreed_savings"]) == Decimal("7800.00")

    async with with_tenant(db, tenant.id):
        updated_negotiation = await db.get(Negotiation, negotiation.id)
        updated_savings = await db.get(SavingsEvent, savings_event.id)
    assert updated_negotiation is not None
    assert updated_negotiation.state == NegotiationState.CLOSED.value
    assert updated_negotiation.closed_outcome == "won"
    assert updated_savings is not None
    assert updated_savings.status == SavingsStage.AGREED.value
    assert updated_savings.agreed_price == Decimal("0.455")
    assert updated_savings.agreed_savings == Decimal("7800.00")
    assert accept_message.id in updated_savings.evidence_ids
    assert updated_savings.approval_id == approval.id


async def test_close_won_from_counter_accept_sets_agreed_6240(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, savings_event, _, _, _ = await _fixture(db, "counter-accept")
    counter_message = await _inbound(
        db,
        negotiation,
        classification={
            "kind": "counter",
            "counter_price": "0.468",
            "quoted_span": "0.468 DAP, Net 30",
            "written_confirmation": True,
        },
    )

    response = await client.post(
        f"/negotiations/{negotiation.id}/close",
        json={"outcome": "won"},
        headers=_headers(tenant, auth_headers, user_id="close-buyer"),
    )

    assert response.status_code == 200
    body = response.json()
    assert Decimal(body["agreed_price"]) == Decimal("0.468")
    assert Decimal(body["agreed_savings"]) == Decimal("6240.00")

    async with with_tenant(db, tenant.id):
        updated_savings = await db.get(SavingsEvent, savings_event.id)
    assert updated_savings is not None
    assert updated_savings.agreed_savings == Decimal("6240.00")
    assert counter_message.id in updated_savings.evidence_ids


async def test_close_won_manual_requires_document_and_price(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, savings_event, _, _, _ = await _fixture(db, "manual")
    document = await _document(db, tenant)
    # A 422 rolls back its request's savepoint, which expires every ORM object
    # touched inside it -- capture plain ids up front instead of re-reading
    # attributes off `negotiation`/`document` between requests.
    tenant_id = tenant.id
    negotiation_id = negotiation.id
    document_id = document.id
    savings_event_id = savings_event.id
    headers = _headers(tenant, auth_headers, user_id="close-buyer")

    missing_price = await client.post(
        f"/negotiations/{negotiation_id}/close",
        json={"outcome": "won", "manual_evidence_document_id": str(document_id)},
        headers=headers,
    )
    assert missing_price.status_code == 422
    assert missing_price.json()["type"] == "won_requires_confirmation"

    missing_document = await client.post(
        f"/negotiations/{negotiation_id}/close",
        json={"outcome": "won", "agreed_price": "0.46"},
        headers=headers,
    )
    assert missing_document.status_code == 422
    assert missing_document.json()["type"] == "won_requires_confirmation"

    both = await client.post(
        f"/negotiations/{negotiation_id}/close",
        json={
            "outcome": "won",
            "manual_evidence_document_id": str(document_id),
            "agreed_price": "0.46",
        },
        headers=headers,
    )
    assert both.status_code == 200
    body = both.json()
    assert Decimal(body["agreed_price"]) == Decimal("0.46")

    async with with_tenant(db, tenant_id):
        updated_savings = await db.get(SavingsEvent, savings_event_id)
    assert updated_savings is not None
    assert document_id in updated_savings.evidence_ids


async def test_manual_price_out_of_range_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, _, _, _, _ = await _fixture(db, "out-of-range")
    await _inbound(
        db,
        negotiation,
        classification={
            "kind": "counter",
            "counter_price": "0.468",
            "quoted_span": "0.468 DAP, Net 30",
        },
    )
    document = await _document(db, tenant)

    response = await client.post(
        f"/negotiations/{negotiation.id}/close",
        json={
            "outcome": "won",
            "manual_evidence_document_id": str(document.id),
            "agreed_price": "0.50",
        },
        headers=_headers(tenant, auth_headers, user_id="close-buyer"),
    )

    assert response.status_code == 422
    assert response.json()["type"] == "manual_price_out_of_range"


async def test_close_lost_cancels_savings_and_marks_opportunity(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, savings_event, _, _, opportunity = await _fixture(
        db, "lost", state=NegotiationState.COUNTER, with_opportunity=True
    )
    assert opportunity is not None

    response = await client.post(
        f"/negotiations/{negotiation.id}/close",
        json={"outcome": "lost", "note": "supplier withdrew the offer"},
        headers=_headers(tenant, auth_headers, user_id="close-buyer"),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "CLOSED"
    assert body["closed_outcome"] == "lost"

    async with with_tenant(db, tenant.id):
        updated_negotiation = await db.get(Negotiation, negotiation.id)
        updated_savings = await db.get(SavingsEvent, savings_event.id)
        updated_opportunity = await db.get(Opportunity, opportunity.id)
    assert updated_negotiation is not None
    assert updated_negotiation.state == NegotiationState.CLOSED.value
    assert updated_negotiation.closed_outcome == "lost"
    assert updated_savings is not None
    assert updated_savings.status == SavingsStage.CANCELLED.value
    assert updated_savings.agreed_price is None
    assert updated_opportunity is not None
    assert updated_opportunity.status == OpportunityStatus.LOST.value


async def test_realized_untouched(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, savings_event, _, _, _ = await _fixture(
        db, "realized", identified_savings=Decimal("9000.00")
    )
    accept_message = await _inbound(
        db,
        negotiation,
        classification={
            "kind": "accept",
            "counter_price": "0.455",
            "quoted_span": "We accept 0.455 DAP",
        },
    )

    response = await client.post(
        f"/negotiations/{negotiation.id}/close",
        json={"outcome": "won", "confirmation_message_id": str(accept_message.id)},
        headers=_headers(tenant, auth_headers, user_id="close-buyer"),
    )
    assert response.status_code == 200

    async with with_tenant(db, tenant.id):
        updated_savings = await db.get(SavingsEvent, savings_event.id)
    assert updated_savings is not None
    assert updated_savings.realized_price is None
    assert updated_savings.realized_savings is None
    assert updated_savings.realized_at is None
    assert updated_savings.invoice_ids == []
    assert updated_savings.identified_savings == Decimal("9000.00")


async def test_audit_and_evidence_refs(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, savings_event, _, approval, _ = await _fixture(db, "audit")
    accept_message = await _inbound(
        db,
        negotiation,
        classification={
            "kind": "accept",
            "counter_price": "0.455",
            "quoted_span": "We accept 0.455 DAP",
        },
    )

    response = await client.post(
        f"/negotiations/{negotiation.id}/close",
        json={"outcome": "won", "confirmation_message_id": str(accept_message.id)},
        headers=_headers(tenant, auth_headers, user_id="close-buyer"),
    )
    assert response.status_code == 200

    async with with_tenant(db, tenant.id):
        rows = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.entity_type == "negotiation",
                    AuditLog.entity_id == negotiation.id,
                    AuditLog.action == "negotiation.transition",
                )
            )
        ).all()
        updated_savings = await db.get(SavingsEvent, savings_event.id)

    close_rows = [
        row for row in rows if row.after is not None and row.after.get("event") == "close_won"
    ]
    assert len(close_rows) == 1
    assert close_rows[0].before is not None
    assert close_rows[0].before["state"] == NegotiationState.ACCEPT.value

    assert updated_savings is not None
    assert updated_savings.evidence_ids == [accept_message.id]
    assert updated_savings.approval_id == approval.id


async def test_agreed_event_has_acceptance_evidence(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """#610: won writes an evidence row quoting the supplier's written acceptance."""

    tenant, negotiation, savings_event, _, _, _ = await _fixture(db, "acceptance-evidence")
    accept_message = await _inbound(
        db,
        negotiation,
        classification={
            "kind": "accept",
            "counter_price": "0.455",
            "quoted_span": "We accept 0.455 DAP",
        },
    )
    tenant_id, negotiation_id, event_id = tenant.id, negotiation.id, savings_event.id
    message_id = accept_message.id

    response = await client.post(
        f"/negotiations/{negotiation_id}/close",
        json={"outcome": "won", "confirmation_message_id": str(message_id)},
        headers=_headers(tenant, auth_headers, user_id="close-buyer"),
    )
    assert response.status_code == 200

    async with with_tenant(db, tenant_id):
        chain = await evidence_service.build_chain(db, "savings_event", event_id)
        acceptance = [item for item in chain if item.role is EvidenceRole.ACCEPTANCE]
        assert len(acceptance) == 1
        assert acceptance[0].source_type.value == "negotiation_message"
        assert acceptance[0].source_id == message_id
        assert acceptance[0].quoted_text == "We accept 0.455 DAP"

        rows = await savings_analytics.events(db)
        refs = [ref for ref in rows[0].evidence if ref.role is EvidenceRole.ACCEPTANCE]
        assert len(refs) == 1
        assert refs[0].reference == "Supplier email"
        assert refs[0].supplier_name == "Meridian Supplies"
        assert refs[0].href == f"/negotiations/{negotiation_id}"


__all__: list[str] = []

COVERS = [
    "POST /negotiations/{negotiation_id}/close",
]


async def test_close_cancels_pending_approvals(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, _, _, decided, _ = await _fixture(
        db, "cancel-pending", state=NegotiationState.WAITING_APPROVAL
    )
    async with with_tenant(db, tenant.id):
        draft = NegotiationMessage.new(
            tenant_id=tenant.id,
            negotiation_id=negotiation.id,
            round=1,
            direction="out",
            status="draft",
            body="We need 0.44 DAP.",
        )
        db.add(draft)
        await db.flush()
        pending = Approval.new(
            tenant_id=tenant.id,
            subject_type="negotiation_message",
            subject_id=draft.id,
            risk_tier=RiskTier.HIGH,
            requested_by=decided.requested_by,
            reason="",
        )
        db.add(pending)
        await db.flush()
    pending_id, decided_id, tenant_id = pending.id, decided.id, tenant.id

    response = await client.post(
        f"/negotiations/{negotiation.id}/close",
        json={"outcome": "lost"},
        headers=_headers(tenant, auth_headers, user_id="close-buyer"),
    )

    assert response.status_code == 200
    async with with_tenant(db, tenant_id):
        cancelled = await db.get(Approval, pending_id, populate_existing=True)
        untouched = await db.get(Approval, decided_id, populate_existing=True)
        audit_row = await db.scalar(
            select(AuditLog).where(
                AuditLog.entity_id == pending_id, AuditLog.action == "approval.cancelled"
            )
        )
    assert cancelled is not None
    assert cancelled.status == ApprovalStatus.CANCELLED.value
    assert untouched is not None
    assert untouched.status == ApprovalStatus.APPROVED.value
    assert audit_row is not None

    queue = await client.get(
        "/approvals?status=pending",
        headers=_headers(tenant, auth_headers, user_id="close-admin", role="admin"),
    )
    assert queue.status_code == 200
    assert queue.json() == []
