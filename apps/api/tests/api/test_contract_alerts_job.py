"""Contract renewal/expiry alert job integration tests (issue #245)."""

from datetime import date
from uuid import UUID, uuid4

import pytest
from app.db.tenant import with_tenant
from app.jobs.contract_alerts import contract_alerts
from app.models.audit import AuditLog
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.review import ReviewItem, ReviewStatus
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    token = uuid4().hex[:8]
    tenant = Tenant.new(f"Contract alerts {label}", f"contract-alerts-{label}-{token}")
    db.add(tenant)
    await db.commit()
    return tenant


async def _apex_contract(db: AsyncSession, tenant_id: UUID) -> Contract:
    """Build CON-11 Apex: expires 2026-09-30, 60d auto-renew notice."""

    supplier = Supplier.new(
        tenant_id=tenant_id,
        name="Apex Packaging Co",
        normalized_name="apex packaging co",
    )
    db.add(supplier)
    await db.flush()

    contract = Contract.new(
        tenant_id=tenant_id,
        supplier_id=supplier.id,
        effective_at=date(2025, 10, 1),
        reference="CON-11",
        expires_at=date(2026, 9, 30),
    )
    db.add(contract)
    await db.flush()

    db.add(
        ContractConstraint.new(
            tenant_id=tenant_id,
            contract_id=contract.id,
            kind=ConstraintKind.RENEWAL,
            value={"auto": True, "term_months": 12, "notice_days": 60},
            clause_text="Auto-renew 12m unless 60d notice",
        )
    )
    await db.flush()
    return contract


@pytest.mark.asyncio
async def test_seed_apex_missed_notice_creates_admin_item_once(db: AsyncSession) -> None:
    tenant = await _tenant(db, "apex")
    async with with_tenant(db, tenant.id):
        await _apex_contract(db, tenant.id)
        await contract_alerts(db, {"today": "2026-09-09"})

        items = list(
            (
                await db.scalars(
                    select(ReviewItem).where(
                        ReviewItem.tenant_id == tenant.id,
                        ReviewItem.kind == "contract_renewal",
                    )
                )
            ).all()
        )
        item = items[0]
        audits = list(
            (
                await db.scalars(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tenant.id,
                        AuditLog.action == "contract.alert_raised",
                        AuditLog.entity_id == item.id,
                    )
                )
            ).all()
        )

    assert len(items) == 1
    assert item.status == ReviewStatus.OPEN.value
    assert item.audience == "admin"
    assert item.reason == "notice deadline 2026-08-01 missed, auto-renews 2026-09-30"
    assert len(audits) == 1


@pytest.mark.asyncio
async def test_rerun_no_duplicate(db: AsyncSession) -> None:
    tenant = await _tenant(db, "rerun")
    async with with_tenant(db, tenant.id):
        await _apex_contract(db, tenant.id)
        await contract_alerts(db, {"today": "2026-09-09"})
        first_run = list(
            (await db.scalars(select(ReviewItem).where(ReviewItem.tenant_id == tenant.id))).all()
        )

        await contract_alerts(db, {"today": "2026-09-09"})
        second_run = list(
            (await db.scalars(select(ReviewItem).where(ReviewItem.tenant_id == tenant.id))).all()
        )

    assert len(first_run) > 0
    assert len(second_run) == len(first_run)
    assert {item.id for item in second_run} == {item.id for item in first_run}


COVERS: list[str] = []
