"""Do-not-cite enforcement: the evidence builder excludes confidential supplier data.

Plan section 10: the control lives in the evidence builder, not in a prompt.
``test_firewall_blocks_claim_citing_excluded_evidence`` proves that even a claim
that cites excluded evidence -- as if a prompt instruction to withhold it were
ignored -- is still blocked by ``app/services/firewall.py``, which only ever
consults ``FirewallContext.excluded_evidence_ids`` produced here.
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
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.evidence import EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.opportunity import Opportunity, OpportunityConfidence, OpportunityKind
from app.models.price_observation import PriceObservation, SourceType
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.rules.claim_verify import Claim, FirewallContext
from app.services import evidence as evidence_service
from app.services import firewall
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"DoNotCite {label} {suffix}", f"do-not-cite-{label}-{suffix}")
    user = AppUser(
        id=uuid4(),
        auth_user_id=f"do-not-cite-user-{suffix}",
        email=f"{suffix}@example.test",
        name="Do Not Cite Test User",
    )
    db.add_all([tenant, user])
    await db.flush()
    await db.commit()
    return tenant


async def _suppliers(db: AsyncSession, tenant: Tenant) -> tuple[Supplier, Supplier]:
    async with with_tenant(db, tenant.id):
        apex = Supplier.new(tenant_id=tenant.id, name="Apex Packaging", normalized_name="apex")
        meridian = Supplier.new(
            tenant_id=tenant.id, name="Meridian Foods", normalized_name="meridian"
        )
        db.add_all([apex, meridian])
        await db.flush()
        return apex, meridian


async def _negotiation(db: AsyncSession, tenant: Tenant, *, recipient: Supplier) -> Negotiation:
    async with with_tenant(db, tenant.id):
        user = (await db.execute(select(AppUser))).scalars().first()
        item = CanonicalItem.new(tenant_id=tenant.id, name="Nitrile gloves", base_unit="each")
        db.add(item)
        await db.flush()
        opportunity = Opportunity.new(
            tenant_id=tenant.id,
            kind=OpportunityKind.CHEAPER_QUOTE,
            supplier_id=recipient.id,
            alternative_type="quote_line",
            alternative_id=uuid4(),
            confidence=OpportunityConfidence.PROBABLE,
            currency="USD",
            annual_volume=Decimal("1000"),
            dedupe_key=f"do-not-cite-{uuid4().hex}",
            last_scanned_at=datetime(2026, 3, 1, tzinfo=UTC),
        )
        db.add(opportunity)
        await db.flush()
        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=recipient.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,  # type: ignore[union-attr]
            currency="USD",
            opportunity_id=opportunity.id,
        )
        db.add(negotiation)
        await db.flush()
        return negotiation


async def _price_evidence(
    db: AsyncSession, tenant: Tenant, supplier: Supplier, *, quoted_price: Decimal
) -> UUID:
    async with with_tenant(db, tenant.id):
        item = (await db.execute(select(CanonicalItem))).scalars().first()
        observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,  # type: ignore[union-attr]
            supplier_id=supplier.id,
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
        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=observation.id,
            quoted_text=f"{quoted_price} per unit",
        )
        return evidence.id


async def _contract_constraint_evidence(
    db: AsyncSession, tenant: Tenant, supplier: Supplier, *, confidential: bool
) -> UUID:
    async with with_tenant(db, tenant.id):
        contract = Contract.new(
            tenant_id=tenant.id, supplier_id=supplier.id, effective_at=date(2026, 1, 1)
        )
        db.add(contract)
        await db.flush()
        pricing = ContractConstraint.new(
            tenant_id=tenant.id,
            contract_id=contract.id,
            kind=ConstraintKind.PRICING,
            value={"unit_price": "0.44"},
            clause_text="Unit price is 0.44 per unit.",
        )
        db.add(pricing)
        if confidential:
            db.add(
                ContractConstraint.new(
                    tenant_id=tenant.id,
                    contract_id=contract.id,
                    kind=ConstraintKind.CONFIDENTIALITY,
                    value={"pricing_confidential": True},
                    clause_text="Pricing terms are confidential.",
                )
            )
        await db.flush()
        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.CONTRACT_CONSTRAINT,
            source_id=pricing.id,
            quoted_text="Unit price is 0.44 per unit.",
        )
        return evidence.id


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


@pytest.mark.asyncio
async def test_apex_price_excluded_when_flag_on(db: AsyncSession) -> None:
    tenant = await _tenant(db, "flag-on")
    apex, meridian = await _suppliers(db, tenant)
    negotiation = await _negotiation(db, tenant, recipient=meridian)
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    evidence_id = await _price_evidence(db, tenant, apex, quoted_price=Decimal("0.520"))
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=evidence_id,
        role=EvidenceRole.BASELINE,
    )

    async with with_tenant(db, tenant.id):
        result = await evidence_service.build_for_message(db, negotiation)

    assert result.allowed == []
    assert len(result.excluded) == 1
    assert result.excluded[0].evidence_id == evidence_id
    assert result.excluded[0].supplier_id == apex.id
    assert result.excluded[0].reason == "supplier_do_not_cite"


@pytest.mark.asyncio
async def test_apex_price_allowed_when_flag_off(db: AsyncSession) -> None:
    tenant = await _tenant(db, "flag-off")
    apex, meridian = await _suppliers(db, tenant)
    await _set_do_not_cite(db, tenant, apex, value=False)
    negotiation = await _negotiation(db, tenant, recipient=meridian)
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    evidence_id = await _price_evidence(db, tenant, apex, quoted_price=Decimal("0.520"))
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=evidence_id,
        role=EvidenceRole.BASELINE,
    )

    async with with_tenant(db, tenant.id):
        result = await evidence_service.build_for_message(db, negotiation)

    assert result.excluded == []
    assert [item.evidence_id for item in result.allowed] == [evidence_id]


@pytest.mark.asyncio
async def test_recipient_own_evidence_always_allowed(db: AsyncSession) -> None:
    tenant = await _tenant(db, "own-evidence")
    _apex, meridian = await _suppliers(db, tenant)
    negotiation = await _negotiation(db, tenant, recipient=meridian)
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    # Meridian's own do_not_cite defaults True, same as any new supplier -- it must not
    # exclude a recipient's own data from a message sent to that same recipient.
    evidence_id = await _price_evidence(db, tenant, meridian, quoted_price=Decimal("0.468"))
    await _link_opportunity(
        db, tenant, opportunity_id=opportunity_id, evidence_id=evidence_id, role=EvidenceRole.QUOTE
    )

    async with with_tenant(db, tenant.id):
        result = await evidence_service.build_for_message(db, negotiation)

    assert result.excluded == []
    assert [item.evidence_id for item in result.allowed] == [evidence_id]


@pytest.mark.asyncio
async def test_confidentiality_constraint_excludes_even_if_flag_off(db: AsyncSession) -> None:
    tenant = await _tenant(db, "confidential")
    apex, meridian = await _suppliers(db, tenant)
    await _set_do_not_cite(db, tenant, apex, value=False)
    negotiation = await _negotiation(db, tenant, recipient=meridian)
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    evidence_id = await _contract_constraint_evidence(db, tenant, apex, confidential=True)
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=evidence_id,
        role=EvidenceRole.CONTRACT,
    )

    async with with_tenant(db, tenant.id):
        result = await evidence_service.build_for_message(db, negotiation)

    assert result.allowed == []
    assert len(result.excluded) == 1
    assert result.excluded[0].evidence_id == evidence_id
    assert result.excluded[0].supplier_id == apex.id
    assert result.excluded[0].reason == "contract_confidentiality"


@pytest.mark.asyncio
async def test_derived_aggregate_including_confidential_excluded(db: AsyncSession) -> None:
    tenant = await _tenant(db, "derived")
    apex, meridian = await _suppliers(db, tenant)
    negotiation = await _negotiation(db, tenant, recipient=meridian)
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    apex_evidence_id = await _price_evidence(db, tenant, apex, quoted_price=Decimal("0.520"))
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=apex_evidence_id,
        role=EvidenceRole.BASELINE,
    )
    median_evidence_id = await _price_evidence(db, tenant, meridian, quoted_price=Decimal("0.500"))
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=median_evidence_id,
        role=EvidenceRole.CALC,
    )

    async with with_tenant(db, tenant.id):
        result = await evidence_service.build_for_message(db, negotiation)

    excluded_by_id = {item.evidence_id: item for item in result.excluded}
    assert median_evidence_id in excluded_by_id
    assert excluded_by_id[median_evidence_id].reason == "derived_from_confidential"
    assert median_evidence_id not in [item.evidence_id for item in result.allowed]


@pytest.mark.asyncio
async def test_firewall_blocks_claim_citing_excluded_evidence(db: AsyncSession) -> None:
    tenant = await _tenant(db, "firewall")
    apex, meridian = await _suppliers(db, tenant)
    negotiation = await _negotiation(db, tenant, recipient=meridian)
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    evidence_id = await _price_evidence(db, tenant, apex, quoted_price=Decimal("0.520"))
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=evidence_id,
        role=EvidenceRole.BASELINE,
    )

    async with with_tenant(db, tenant.id):
        message = NegotiationMessage.new(
            tenant_id=tenant.id,
            negotiation_id=negotiation.id,
            round=1,
            direction="out",
            status="draft",
            body="We currently pay 0.520 per unit.",
        )
        db.add(message)
        await db.flush()

        message_evidence = await evidence_service.build_for_message(db, negotiation)
        excluded_evidence_ids = frozenset(item.evidence_id for item in message_evidence.excluded)
        assert evidence_id in excluded_evidence_ids

        # A prompt that ignored the do-not-cite instruction and cited the
        # excluded evidence anyway -- the firewall must still block it.
        claim_id = uuid7()
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.CLAIM,
            subject_id=claim_id,
            evidence_id=evidence_id,
            role=EvidenceRole.BASELINE,
        )
        claim = Claim(
            id=claim_id,
            text="we currently pay 0.520 per unit",
            number=Decimal("0.520"),
            evidence_id=evidence_id,
        )

        result = await firewall.check(
            db,
            message_text="We currently pay 0.520 per unit.",
            claims=[claim],
            context=FirewallContext(
                negotiation_message_id=message.id,
                excluded_evidence_ids=excluded_evidence_ids,
            ),
        )

    assert result.ok is False
    assert result.claims[0].status is firewall.ClaimStatus.EXCLUDED
    assert result.claims[0].reason == "excluded_evidence"


@pytest.mark.asyncio
async def test_flag_change_audited(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "audit")
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    created = await client.post(
        "/suppliers", headers=headers, json={"name": "Apex Packaging Audit"}
    )
    assert created.status_code == 201
    supplier_id = created.json()["id"]
    assert created.json()["do_not_cite"] is True

    response = await client.patch(
        f"/suppliers/{supplier_id}", headers=headers, json={"do_not_cite": False}
    )

    assert response.status_code == 200
    assert response.json()["do_not_cite"] is False
    async with with_tenant(db, tenant.id):
        audit_row = await db.scalar(
            select(AuditLog).where(
                AuditLog.action == "supplier.update",
                AuditLog.entity_id == UUID(supplier_id),
            )
        )
    assert audit_row is not None
    assert audit_row.before is not None and audit_row.before["do_not_cite"] is True
    assert audit_row.after is not None and audit_row.after["do_not_cite"] is False


COVERS = [
    "PATCH /suppliers/{supplier_id}",
    "POST /suppliers",
]
