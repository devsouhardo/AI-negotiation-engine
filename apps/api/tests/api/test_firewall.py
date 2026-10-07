"""The evidence firewall: source verification, recalculation, and block-to-review."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.base import uuid7
from app.db.tenant import with_tenant
from app.models.evidence import EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.price_observation import PriceObservation, SourceType
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewItem, ReviewKind
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.rules.claim_verify import Claim, ClaimKind, Derivation, FirewallContext
from app.rules.policy import PolicyResult, Violation
from app.services import evidence as evidence_service
from app.services import firewall
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"Firewall {label} {suffix}", f"firewall-{label}-{suffix}")
    user = AppUser(
        id=uuid4(),
        auth_user_id=f"firewall-user-{suffix}",
        email=f"{suffix}@example.test",
        name="Firewall Test User",
    )
    db.add_all([tenant, user])
    await db.flush()
    await db.commit()
    return tenant


async def _negotiation(db: AsyncSession, tenant: Tenant) -> tuple[Negotiation, NegotiationMessage]:
    async with with_tenant(db, tenant.id):
        user = (await db.execute(select(AppUser))).scalars().first()
        supplier = Supplier.new(tenant_id=tenant.id, name="Apex Packaging", normalized_name="apex")
        item = CanonicalItem.new(tenant_id=tenant.id, name="Nitrile gloves", base_unit="each")
        db.add_all([supplier, item])
        await db.flush()
        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,  # type: ignore[union-attr]
            currency="USD",
        )
        db.add(negotiation)
        await db.flush()
        message = NegotiationMessage.new(
            tenant_id=tenant.id,
            negotiation_id=negotiation.id,
            round=1,
            direction="out",
            status="draft",
            body="draft",
        )
        db.add(message)
        await db.flush()
        return negotiation, message


async def _baseline_evidence(
    db: AsyncSession, tenant: Tenant, *, quoted_price: Decimal = Decimal("0.520")
) -> UUID:
    async with with_tenant(db, tenant.id):
        supplier = (await db.execute(select(Supplier))).scalars().first()
        item = (await db.execute(select(CanonicalItem))).scalars().first()
        observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,  # type: ignore[union-attr]
            supplier_id=supplier.id,  # type: ignore[union-attr]
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=datetime(2026, 3, 1, tzinfo=UTC),
            quoted_price=quoted_price,
            quoted_unit="each",
            currency="USD",
            tax_included=False,
        )
        db.add(observation)
        await db.flush()
        observation.normalized_unit_price = quoted_price
        await db.flush()
        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=observation.id,
            quoted_text=f"{quoted_price} per unit",
        )
        return evidence.id


async def _quote_evidence(
    db: AsyncSession,
    tenant: Tenant,
    *,
    quoted_price: Decimal,
    normalized_unit_price: Decimal | None = None,
    quoted_text: str | None = None,
) -> UUID:
    async with with_tenant(db, tenant.id):
        supplier = (await db.execute(select(Supplier))).scalars().first()
        supplier_quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,  # type: ignore[union-attr]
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
        line.normalized_unit_price = normalized_unit_price
        db.add(line)
        await db.flush()
        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.QUOTE_LINE,
            source_id=line.id,
            quoted_text=quoted_text or f"{quoted_price} per unit",
        )
        return evidence.id


async def _link(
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


@pytest.mark.asyncio
async def test_all_claims_verified_ok(db: AsyncSession) -> None:
    tenant = await _tenant(db, "ok")
    _, message = await _negotiation(db, tenant)
    evidence_id = await _quote_evidence(db, tenant, quoted_price=Decimal("0.468"))
    claim_id = uuid7()
    await _link(db, tenant, claim_id=claim_id, evidence_id=evidence_id, role=EvidenceRole.QUOTE)

    claim = Claim(
        id=claim_id,
        text="the new price is 0.468 per unit",
        number=Decimal("0.468"),
        evidence_id=evidence_id,
    )
    async with with_tenant(db, tenant.id):
        result = await firewall.check(
            db,
            message_text="Confirming the new price is 0.468 per unit.",
            claims=[claim],
            context=FirewallContext(negotiation_message_id=message.id),
        )

    assert result.ok is True
    assert result.claims[0].status is firewall.ClaimStatus.OK


@pytest.mark.gate
@pytest.mark.asyncio
async def test_derived_landed_price_recalculated_from_normalized_quote(db: AsyncSession) -> None:
    tenant = await _tenant(db, "derived-landed")
    _, message = await _negotiation(db, tenant)
    evidence_id = await _quote_evidence(
        db,
        tenant,
        quoted_price=Decimal("0.550000"),
        normalized_unit_price=Decimal("0.488333"),
        quoted_text="Supplier quoted 0.550000 per unit before tax and freight.",
    )
    claim_id = uuid7()
    await _link(db, tenant, claim_id=claim_id, evidence_id=evidence_id, role=EvidenceRole.QUOTE)

    claim = Claim(
        id=claim_id,
        text="the landed price is 0.49 per unit",
        number=Decimal("0.49"),
        evidence_id=evidence_id,
        kind=ClaimKind.DERIVED,
        derivation=Derivation(
            op="landed_price",
            inputs={"price": Decimal("999.999")},
            currency="USD",
        ),
    )
    async with with_tenant(db, tenant.id):
        result = await firewall.check(
            db,
            message_text="The landed price is 0.49 per unit.",
            claims=[claim],
            context=FirewallContext(negotiation_message_id=message.id),
        )

    assert claim.kind is ClaimKind.DERIVED
    assert result.ok is True
    assert result.claims[0].status is firewall.ClaimStatus.OK
    assert result.claims[0].recalculated == Decimal("0.49")


@pytest.mark.gate
@pytest.mark.asyncio
async def test_fabricated_0_61_blocked_and_review_created(db: AsyncSession) -> None:
    tenant = await _tenant(db, "fabricated")
    _, message = await _negotiation(db, tenant)
    claim_id = uuid7()

    claim = Claim(
        id=claim_id,
        text="you charged us 0.61 in March",
        number=Decimal("0.61"),
        evidence_id=uuid4(),  # a bogus id: never linked to this claim
    )
    async with with_tenant(db, tenant.id):
        result = await firewall.check(
            db,
            message_text="You charged us 0.61 in March.",
            claims=[claim],
            context=FirewallContext(negotiation_message_id=message.id),
        )
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == message.id))

    assert result.ok is False
    assert result.claims[0].status is firewall.ClaimStatus.BLOCKED
    assert result.claims[0].reason == "no evidence"
    assert review is not None
    assert review.kind == ReviewKind.FABRICATED_NUMBER.value


@pytest.mark.gate
@pytest.mark.asyncio
async def test_number_not_in_source_blocked(db: AsyncSession) -> None:
    tenant = await _tenant(db, "mismatch")
    _, message = await _negotiation(db, tenant)
    evidence_id = await _quote_evidence(db, tenant, quoted_price=Decimal("0.468"))
    claim_id = uuid7()
    await _link(db, tenant, claim_id=claim_id, evidence_id=evidence_id, role=EvidenceRole.QUOTE)

    claim = Claim(
        id=claim_id,
        text="the new price is 0.50 per unit",
        number=Decimal("0.50"),
        evidence_id=evidence_id,
    )
    async with with_tenant(db, tenant.id):
        result = await firewall.check(
            db,
            message_text="The new price is 0.50 per unit.",
            claims=[claim],
            context=FirewallContext(negotiation_message_id=message.id),
        )

    assert result.ok is False
    assert result.claims[0].status is firewall.ClaimStatus.BLOCKED
    assert result.claims[0].reason == "number not in source"


@pytest.mark.gate
@pytest.mark.asyncio
async def test_derived_mismatch_blocked_with_both_values(db: AsyncSession) -> None:
    tenant = await _tenant(db, "derived")
    _, message = await _negotiation(db, tenant)
    baseline_id = await _baseline_evidence(db, tenant, quoted_price=Decimal("0.520"))
    quote_id = await _quote_evidence(db, tenant, quoted_price=Decimal("0.468"))
    claim_id = uuid7()
    await _link(db, tenant, claim_id=claim_id, evidence_id=baseline_id, role=EvidenceRole.BASELINE)
    await _link(db, tenant, claim_id=claim_id, evidence_id=quote_id, role=EvidenceRole.QUOTE)

    # The true savings at this volume is 6240.00; the draft claims far more.
    claim = Claim(
        id=claim_id,
        text="you'll save $9,999.00 a year",
        number=Decimal("9999.00"),
        evidence_id=quote_id,
        kind=ClaimKind.DERIVED,
        derivation=Derivation(
            op="savings",
            inputs={"quantity": Decimal("120000")},
            currency="USD",
        ),
    )
    async with with_tenant(db, tenant.id):
        result = await firewall.check(
            db,
            message_text="You'll save $9,999.00 a year.",
            claims=[claim],
            context=FirewallContext(negotiation_message_id=message.id),
        )

    checked = result.claims[0]
    assert result.ok is False
    assert checked.status is firewall.ClaimStatus.BLOCKED
    assert checked.reason is not None
    assert "9999.00" in checked.reason
    assert str(checked.recalculated) in checked.reason


@pytest.mark.gate
@pytest.mark.asyncio
async def test_orphan_number_in_text_blocked(db: AsyncSession) -> None:
    tenant = await _tenant(db, "orphan")
    _, message = await _negotiation(db, tenant)
    evidence_id = await _quote_evidence(db, tenant, quoted_price=Decimal("0.468"))
    claim_id = uuid7()
    await _link(db, tenant, claim_id=claim_id, evidence_id=evidence_id, role=EvidenceRole.QUOTE)

    claim = Claim(
        id=claim_id,
        text="the new price is 0.468 per unit",
        number=Decimal("0.468"),
        evidence_id=evidence_id,
    )
    async with with_tenant(db, tenant.id):
        result = await firewall.check(
            db,
            message_text="The new price is 0.468 per unit, down from 0.61 last quarter.",
            claims=[claim],
            context=FirewallContext(negotiation_message_id=message.id),
        )

    orphan_claims = [c for c in result.claims if c.reason == "unclaimed number"]
    assert result.ok is False
    assert len(orphan_claims) == 1
    assert orphan_claims[0].text == "0.61"


@pytest.mark.asyncio
async def test_excluded_claim_makes_result_not_ok(db: AsyncSession) -> None:
    tenant = await _tenant(db, "excluded")
    _, message = await _negotiation(db, tenant)
    evidence_id = await _quote_evidence(db, tenant, quoted_price=Decimal("0.468"))
    claim_id = uuid7()
    await _link(db, tenant, claim_id=claim_id, evidence_id=evidence_id, role=EvidenceRole.QUOTE)

    claim = Claim(
        id=claim_id,
        text="the new price is 0.468 per unit",
        number=Decimal("0.468"),
        evidence_id=evidence_id,
    )
    async with with_tenant(db, tenant.id):
        result = await firewall.check(
            db,
            message_text="Confirming the new price is 0.468 per unit.",
            claims=[claim],
            context=FirewallContext(
                negotiation_message_id=message.id,
                excluded_evidence_ids=frozenset({evidence_id}),
            ),
        )

    assert result.ok is False
    assert result.claims[0].status is firewall.ClaimStatus.EXCLUDED


@pytest.mark.asyncio
async def test_policy_violation_blocks(db: AsyncSession) -> None:
    tenant = await _tenant(db, "policy")
    _, message = await _negotiation(db, tenant)
    evidence_id = await _quote_evidence(db, tenant, quoted_price=Decimal("0.468"))
    claim_id = uuid7()
    await _link(db, tenant, claim_id=claim_id, evidence_id=evidence_id, role=EvidenceRole.QUOTE)

    claim = Claim(
        id=claim_id,
        text="the new price is 0.468 per unit",
        number=Decimal("0.468"),
        evidence_id=evidence_id,
    )
    policy_result = PolicyResult(
        ok=False,
        violations=(Violation(code="concession_exceeds_limit", detail="too deep"),),
    )
    async with with_tenant(db, tenant.id):
        result = await firewall.check(
            db,
            message_text="Confirming the new price is 0.468 per unit.",
            claims=[claim],
            context=FirewallContext(negotiation_message_id=message.id, policy_result=policy_result),
        )
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == message.id))

    assert result.ok is False
    assert result.claims[0].status is firewall.ClaimStatus.OK
    assert any("concession_exceeds_limit" in (c.reason or "") for c in result.claims)
    assert review is not None
    assert review.kind == ReviewKind.FIREWALL_BLOCKED.value


@pytest.mark.asyncio
async def test_result_persisted_on_message(db: AsyncSession) -> None:
    tenant = await _tenant(db, "persist")
    _, message = await _negotiation(db, tenant)
    evidence_id = await _quote_evidence(db, tenant, quoted_price=Decimal("0.468"))
    claim_id = uuid7()
    await _link(db, tenant, claim_id=claim_id, evidence_id=evidence_id, role=EvidenceRole.QUOTE)

    claim = Claim(
        id=claim_id,
        text="the new price is 0.468 per unit",
        number=Decimal("0.468"),
        evidence_id=evidence_id,
    )
    async with with_tenant(db, tenant.id):
        await firewall.check(
            db,
            message_text="Confirming the new price is 0.468 per unit.",
            claims=[claim],
            context=FirewallContext(negotiation_message_id=message.id),
        )
        persisted = await db.scalar(
            select(NegotiationMessage).where(NegotiationMessage.id == message.id)
        )

    assert persisted is not None
    assert persisted.firewall_result is not None
    assert persisted.firewall_result["ok"] is True
    assert persisted.status == "draft"


async def _edit_then_submit(
    client: httpx.AsyncClient,
    auth_headers: Callable[..., dict[str, str]],
    tenant: Tenant,
    negotiation: Negotiation,
    body: str,
) -> tuple[list[dict[str, object]], httpx.Response]:
    """Save ``body`` as the buyer's edit, then submit; return the blocked claims and the submit."""

    headers = auth_headers(tenant.id, "buyer", user_id="buyer1", org_id=tenant.auth_org_id)
    edit = await client.put(
        f"/negotiations/{negotiation.id}/draft", headers=headers, json={"body": body}
    )
    assert edit.status_code == 200
    claims = edit.json()["firewall_result"]["claims"]
    submit = await client.post(f"/negotiations/{negotiation.id}/submit", headers=headers)
    return [claim for claim in claims if claim["status"] == "blocked"], submit


@pytest.mark.asyncio
async def test_draft_with_spelled_number_blocks_submit(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "spelled")
    negotiation, _ = await _negotiation(db, tenant)

    blocked, submit = await _edit_then_submit(
        client,
        auth_headers,
        tenant,
        negotiation,
        "A competitor quoted us forty-two cents per glove last week and you overcharged us"
        " by twelve percent in March.",
    )

    assert [(claim["text"], claim["reason"]) for claim in blocked] == [
        ("forty-two", "unclaimed number"),
        ("twelve", "unclaimed number"),
    ]
    assert submit.status_code == 409
    assert submit.json()["type"] == "draft_blocked"


@pytest.mark.asyncio
async def test_draft_naming_do_not_cite_supplier_blocks_submit(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "names")
    negotiation, _ = await _negotiation(db, tenant)
    async with with_tenant(db, tenant.id):
        db.add_all(
            [
                Supplier.new(
                    tenant_id=tenant.id,
                    name="Crestline Distribution",
                    normalized_name="crestline distribution",
                ),
                Supplier.new(
                    tenant_id=tenant.id,
                    name="Meridian Supplies",
                    normalized_name="meridian supplies",
                    do_not_cite=False,
                ),
            ]
        )
        await db.flush()

    # The recipient (Apex) and a citable supplier (Meridian) may be named; Crestline may not.
    blocked, submit = await _edit_then_submit(
        client,
        auth_headers,
        tenant,
        negotiation,
        "Dear Apex Packaging team, Meridian and Crestline already offer us better terms.",
    )

    assert [(claim["text"], claim["reason"]) for claim in blocked] == [
        ("Crestline", "do-not-cite supplier")
    ]
    assert submit.status_code == 409
    assert submit.json()["type"] == "draft_blocked"


COVERS: list[str] = []
