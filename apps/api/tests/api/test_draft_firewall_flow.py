"""Firewall integration on drafts (#254): block, review routing, edit, recheck.

Reproduces the product mock's fabricated-number walk end to end through the
API: draft an ask that verifies clean, edit in a fabricated number and watch
it block and route to review, hit the firewall wall on submit, then remove
the unsourced claim and watch it unblock and the review item resolve itself.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.base import uuid7
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.evidence import EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.opportunity import Opportunity, OpportunityConfidence, OpportunityKind
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewItem, ReviewStatus
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.services import evidence as evidence_service
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"DraftFirewall {label} {suffix}", f"draft-firewall-{label}-{suffix}")
    user = AppUser(
        id=uuid4(),
        auth_user_id=f"draft-firewall-user-{suffix}",
        email=f"{suffix}@example.test",
        name="Draft Firewall Test User",
    )
    db.add_all([tenant, user])
    await db.flush()
    await db.commit()
    return tenant


def _headers(
    tenant: Tenant, auth_headers: Callable[..., dict[str, str]], *, user_id: str = "buyer1"
) -> dict[str, str]:
    return auth_headers(tenant.id, "buyer", user_id=user_id, org_id=tenant.auth_org_id)


async def _supplier(db: AsyncSession, tenant: Tenant, name: str) -> Supplier:
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(
            tenant_id=tenant.id, name=name, normalized_name=name.lower().replace(" ", "-")
        )
        db.add(supplier)
        await db.flush()
        return supplier


async def _negotiation(
    db: AsyncSession, tenant: Tenant, supplier: Supplier, *, opportunity_id: UUID | None = None
) -> Negotiation:
    async with with_tenant(db, tenant.id):
        user = (await db.execute(select(AppUser))).scalars().first()
        item = CanonicalItem.new(tenant_id=tenant.id, name="Nitrile gloves", base_unit="each")
        db.add(item)
        await db.flush()
        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,  # type: ignore[union-attr]
            currency="USD",
            opportunity_id=opportunity_id,
        )
        db.add(negotiation)
        await db.flush()
        return negotiation


async def _opportunity(db: AsyncSession, tenant: Tenant, recipient: Supplier) -> Opportunity:
    async with with_tenant(db, tenant.id):
        opportunity = Opportunity.new(
            tenant_id=tenant.id,
            kind=OpportunityKind.CHEAPER_QUOTE,
            supplier_id=recipient.id,
            alternative_type="quote_line",
            alternative_id=uuid4(),
            confidence=OpportunityConfidence.PROBABLE,
            currency="USD",
            annual_volume=Decimal("1000"),
            dedupe_key=f"draft-firewall-{uuid4().hex}",
            last_scanned_at=datetime(2026, 3, 1, tzinfo=UTC),
        )
        db.add(opportunity)
        await db.flush()
        return opportunity


async def _quote_evidence(
    db: AsyncSession, tenant: Tenant, supplier: Supplier, *, quoted_price: Decimal
) -> UUID:
    async with with_tenant(db, tenant.id):
        supplier_quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            quoted_at=date(2026, 7, 20),
            currency="USD",
        )
        db.add(supplier_quote)
        await db.flush()
        line = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=supplier_quote.id,
            line_no=1,
            supplier_description="Nitrile gloves",
            quoted_price=quoted_price,
            quoted_unit="each",
            currency="USD",
            tax_included=False,
        )
        db.add(line)
        await db.flush()
        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.QUOTE_LINE,
            source_id=line.id,
            quoted_text=f"{quoted_price} per unit",
        )
        return evidence.id


async def _link_claim(
    db: AsyncSession, tenant: Tenant, *, claim_id: UUID, evidence_id: UUID, role: EvidenceRole
) -> None:
    async with with_tenant(db, tenant.id):
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.CLAIM,
            subject_id=claim_id,
            evidence_id=evidence_id,
            role=role,
        )


async def _link_opportunity(
    db: AsyncSession,
    tenant: Tenant,
    *,
    opportunity_id: UUID,
    evidence_id: UUID,
    role: EvidenceRole,
) -> None:
    async with with_tenant(db, tenant.id):
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.OPPORTUNITY,
            subject_id=opportunity_id,
            evidence_id=evidence_id,
            role=role,
        )


async def _set_do_not_cite(
    db: AsyncSession, tenant: Tenant, supplier: Supplier, *, value: bool
) -> None:
    async with with_tenant(db, tenant.id):
        row = await db.get(Supplier, supplier.id)
        row.do_not_cite = value  # type: ignore[union-attr]
        await db.flush()


def _claim_json(
    claim_id: UUID, *, text: str, number: str, evidence_id: UUID, kind: str = "present"
) -> dict[str, object]:
    return {
        "id": str(claim_id),
        "text": text,
        "number": number,
        "evidence_id": str(evidence_id),
        "kind": kind,
        "derivation": None,
        "rounded": False,
        "precision": None,
    }


async def _message(
    db: AsyncSession,
    tenant: Tenant,
    negotiation: Negotiation,
    *,
    body: str,
    claims: list[object],
) -> NegotiationMessage:
    async with with_tenant(db, tenant.id):
        message = NegotiationMessage.new(
            tenant_id=tenant.id,
            negotiation_id=negotiation.id,
            round=negotiation.round,
            direction="out",
            status="draft",
            body=body,
            claims=claims,
        )
        db.add(message)
        await db.flush()
        return message


async def _review_item(db: AsyncSession, tenant: Tenant, message_id: UUID) -> ReviewItem | None:
    async with with_tenant(db, tenant.id):
        item = await db.scalar(
            select(ReviewItem).where(ReviewItem.dedupe_key == f"firewall:{message_id}")
        )
        return item


async def _get_message(db: AsyncSession, tenant: Tenant, message_id: UUID) -> NegotiationMessage:
    async with with_tenant(db, tenant.id):
        message = await db.get(NegotiationMessage, message_id)
        assert message is not None
        return message


async def _ok_setup(
    db: AsyncSession, label: str
) -> tuple[Tenant, Negotiation, NegotiationMessage, UUID, UUID]:
    """A tenant, negotiation, and a message whose one claim verifies clean."""

    tenant = await _tenant(db, label)
    supplier = await _supplier(db, tenant, "Apex Packaging")
    negotiation = await _negotiation(db, tenant, supplier)
    evidence_id = await _quote_evidence(db, tenant, supplier, quoted_price=Decimal("0.468"))
    claim_id = uuid7()
    await _link_claim(
        db, tenant, claim_id=claim_id, evidence_id=evidence_id, role=EvidenceRole.QUOTE
    )
    message = await _message(
        db,
        tenant,
        negotiation,
        body="You quoted 0.468 per unit.",
        claims=[
            _claim_json(
                claim_id, text="You quoted 0.468 per unit", number="0.468", evidence_id=evidence_id
            )
        ],
    )
    return tenant, negotiation, message, claim_id, evidence_id


@pytest.mark.asyncio
async def test_ok_draft_status_draft(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, message, _claim_id, _evidence_id = await _ok_setup(db, "ok")

    response = await client.post(
        f"/negotiations/{negotiation.id}/draft/recheck", headers=_headers(tenant, auth_headers)
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "draft"
    assert body["firewall_result"]["ok"] is True
    persisted = await _get_message(db, tenant, message.id)
    assert persisted.status == "draft"


@pytest.mark.gate
@pytest.mark.asyncio
async def test_edit_adding_0_61_blocks_and_creates_review_rv(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, message, _claim_id, _evidence_id = await _ok_setup(db, "fabricated")

    response = await client.put(
        f"/negotiations/{negotiation.id}/draft",
        headers=_headers(tenant, auth_headers),
        json={"body": "You quoted 0.468 per unit. We also expect an extra 0.61 discount."},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "blocked"
    assert body["firewall_result"]["ok"] is False
    orphan_reasons = [
        claim["reason"] for claim in body["firewall_result"]["claims"] if claim["text"] == "0.61"
    ]
    assert orphan_reasons == ["unclaimed number"]

    review = await _review_item(db, tenant, message.id)
    assert review is not None
    assert review.status == ReviewStatus.OPEN.value
    assert review.kind in ("firewall_blocked", "fabricated_number")


@pytest.mark.gate
@pytest.mark.asyncio
async def test_submit_blocked_409_with_claims(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, _message, _claim_id, _evidence_id = await _ok_setup(db, "submit-blocked")
    headers = _headers(tenant, auth_headers)
    edit = await client.put(
        f"/negotiations/{negotiation.id}/draft",
        headers=headers,
        json={"body": "You quoted 0.468 per unit. We also expect an extra 0.61 discount."},
    )
    assert edit.status_code == 200
    assert edit.json()["status"] == "blocked"

    response = await client.post(f"/negotiations/{negotiation.id}/submit", headers=headers)

    assert response.status_code == 409
    problem = response.json()
    assert problem["type"] == "draft_blocked"
    claim_texts = [claim["text"] for claim in problem["extensions"]["claims"]]
    assert "0.61" in claim_texts


@pytest.mark.asyncio
async def test_remove_claim_action_unblocks_and_resolves(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, message, _claim_id, _evidence_id = await _ok_setup(db, "remove-claim")
    headers = _headers(tenant, auth_headers)
    edit = await client.put(
        f"/negotiations/{negotiation.id}/draft",
        headers=headers,
        json={"body": "You quoted 0.468 per unit. We also expect an extra 0.61 discount."},
    )
    assert edit.status_code == 200
    review = await _review_item(db, tenant, message.id)
    assert review is not None

    response = await client.post(
        f"/review/{review.id}/resolve",
        headers=headers,
        json={"action": "remove_claim", "claim_text": "0.61"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "resolved"

    persisted = await _get_message(db, tenant, message.id)
    assert "0.61" not in persisted.body
    assert persisted.status == "draft"
    assert persisted.firewall_result is not None
    assert persisted.firewall_result["ok"] is True


@pytest.mark.asyncio
async def test_edit_removing_fabricated_number_auto_resolves_review(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """The buyer's own edit (not the review queue's remove_claim action) is the
    other way a blocked draft becomes clean again, and it must auto-resolve
    the open review item the same way (issue 291's e2e journey exercises
    exactly this path: editing the draft in the negotiation workspace)."""

    tenant, negotiation, message, _claim_id, _evidence_id = await _ok_setup(db, "auto-resolve")
    headers = _headers(tenant, auth_headers)
    blocked = await client.put(
        f"/negotiations/{negotiation.id}/draft",
        headers=headers,
        json={"body": "You quoted 0.468 per unit. We also expect an extra 0.61 discount."},
    )
    assert blocked.status_code == 200
    assert blocked.json()["status"] == "blocked"
    review = await _review_item(db, tenant, message.id)
    assert review is not None
    assert review.status == ReviewStatus.OPEN.value

    cleaned = await client.put(
        f"/negotiations/{negotiation.id}/draft",
        headers=headers,
        json={"body": "You quoted 0.468 per unit."},
    )

    assert cleaned.status_code == 200
    assert cleaned.json()["status"] == "draft"
    assert cleaned.json()["firewall_result"]["ok"] is True

    resolved = await _review_item(db, tenant, message.id)
    assert resolved is not None
    assert resolved.status == ReviewStatus.RESOLVED.value
    assert resolved.resolution == {"action": "system_recheck_passed"}


@pytest.mark.asyncio
async def test_recheck_after_do_not_cite_toggle_changes_excluded_claims(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "do-not-cite")
    competitor = await _supplier(db, tenant, "Meridian Foods")
    recipient = await _supplier(db, tenant, "Apex Packaging")
    await _set_do_not_cite(db, tenant, competitor, value=False)
    opportunity = await _opportunity(db, tenant, recipient)
    negotiation = await _negotiation(db, tenant, recipient, opportunity_id=opportunity.id)
    evidence_id = await _quote_evidence(db, tenant, competitor, quoted_price=Decimal("0.520"))
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity.id,
        evidence_id=evidence_id,
        role=EvidenceRole.BASELINE,
    )
    claim_id = uuid7()
    await _link_claim(
        db, tenant, claim_id=claim_id, evidence_id=evidence_id, role=EvidenceRole.BASELINE
    )
    message = await _message(
        db,
        tenant,
        negotiation,
        body="A competitor baseline of 0.520 per unit was referenced.",
        claims=[
            _claim_json(
                claim_id,
                text="A competitor baseline of 0.520 per unit was referenced",
                number="0.520",
                evidence_id=evidence_id,
            )
        ],
    )
    headers = _headers(tenant, auth_headers)

    first = await client.post(f"/negotiations/{negotiation.id}/draft/recheck", headers=headers)
    assert first.status_code == 200
    assert first.json()["firewall_result"]["ok"] is True

    await _set_do_not_cite(db, tenant, competitor, value=True)

    second = await client.post(f"/negotiations/{negotiation.id}/draft/recheck", headers=headers)

    assert second.status_code == 200
    second_body = second.json()
    assert second_body["firewall_result"]["ok"] is False
    assert second_body["firewall_result"]["claims"][0]["status"] == "excluded"
    persisted = await _get_message(db, tenant, message.id)
    assert persisted.status == "blocked"


@pytest.mark.asyncio
async def test_edit_keeping_existing_numbers_keeps_claims(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, _message, claim_id, evidence_id = await _ok_setup(db, "keep-numbers")
    headers = _headers(tenant, auth_headers)

    response = await client.put(
        f"/negotiations/{negotiation.id}/draft",
        headers=headers,
        json={"body": "Confirming again that you quoted 0.468 per unit last week."},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "draft"
    assert body["firewall_result"]["ok"] is True
    assert len(body["claims"]) == 1
    assert body["claims"][0]["id"] == str(claim_id)
    assert body["claims"][0]["evidence_id"] == str(evidence_id)


@pytest.mark.asyncio
async def test_audit_per_check(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, message, _claim_id, _evidence_id = await _ok_setup(db, "audit")
    headers = _headers(tenant, auth_headers)

    first = await client.post(f"/negotiations/{negotiation.id}/draft/recheck", headers=headers)
    assert first.status_code == 200
    second = await client.put(
        f"/negotiations/{negotiation.id}/draft",
        headers=headers,
        json={"body": "Confirming again that you quoted 0.468 per unit last week."},
    )
    assert second.status_code == 200

    async with with_tenant(db, tenant.id):
        rows = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "draft.checked",
                    AuditLog.entity_id == message.id,
                )
            )
        ).all()

    assert len(rows) == 2


__all__: list[str] = []

COVERS = [
    "POST /negotiations/{negotiation_id}/draft/recheck",
    "POST /negotiations/{negotiation_id}/submit",
    "POST /review/{item_id}/resolve",
    "PUT /negotiations/{negotiation_id}/draft",
]
