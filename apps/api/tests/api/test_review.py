"""Review resolution: dismissal needs a reason; tax treatment must be complete."""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.jobs.normalize import normalize_observations
from app.models.audit import AuditLog
from app.models.item import CanonicalItem
from app.models.quote import QuoteLine, QuoteStatus, SupplierQuote
from app.models.review import ReviewItem
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.services.review import route_to_review
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.asyncio
async def test_discard_requires_reason(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"Review discard {suffix}", f"review-discard-{suffix}")
    db.add(tenant)
    await db.commit()
    async with with_tenant(db, tenant.id):
        review = await route_to_review(
            db,
            kind="other",
            subject_type="item",
            subject_id=uuid4(),
            reason="Needs a human decision",
        )
        review_id = review.id
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    url = f"/review/{review_id}/resolve"

    for body in ({"action": "discard"}, {"action": "discard", "reason": "   "}):
        rejected = await client.post(url, headers=headers, json=body)
        assert rejected.status_code == 422
    dismiss = await client.post(f"/review/{review_id}/dismiss", headers=headers)
    assert dismiss.status_code == 422

    response = await client.post(
        url, headers=headers, json={"action": "discard", "reason": "  Duplicate of an invoice  "}
    )

    assert response.status_code == 200
    assert response.json()["status"] == "dismissed"
    assert response.json()["resolution"] == {
        "action": "discard",
        "reason": "Duplicate of an invoice",
    }
    async with with_tenant(db, tenant.id):
        audit = await db.scalar(
            select(AuditLog).where(
                AuditLog.action == "review.resolved", AuditLog.entity_id == review_id
            )
        )
    assert audit is not None
    assert audit.after is not None
    assert audit.after["resolution"] == {"action": "discard", "reason": "Duplicate of an invoice"}


async def _tax_review(db: AsyncSession, label: str) -> tuple[Tenant, QuoteLine, ReviewItem]:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"Review tax {label} {suffix}", f"review-tax-{label}-{suffix}")
    db.add(tenant)
    await db.commit()
    async with with_tenant(db, tenant.id):
        item = CanonicalItem.new(tenant_id=tenant.id, name=f"Gloves {suffix}", base_unit="each")
        supplier = Supplier.new(
            tenant_id=tenant.id, name=f"Supplier {suffix}", normalized_name=uuid4().hex
        )
        db.add_all([item, supplier, TenantSettings.new(tenant.id)])
        await db.flush()
        quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            quoted_at=date(2026, 9, 15),
            currency="USD",
            status=QuoteStatus.EXTRACTED,
        )
        db.add(quote)
        await db.flush()
        line = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=quote.id,
            line_no=1,
            supplier_description=item.name,
            canonical_item_id=item.id,
            quoted_price=Decimal("2.20"),
            quoted_unit="each",
            currency="USD",
            tax_included=None,
            effective_date=date(2026, 9, 15),
        )
        db.add(line)
        await db.flush()
        review = await route_to_review(
            db,
            kind="tax_unresolved",
            subject_type="quote_line",
            subject_id=line.id,
            reason="Tax treatment unknown",
        )
    return tenant, line, review


@pytest.mark.asyncio
async def test_confirm_tax_included_requires_rate(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, line, review = await _tax_review(db, "no-rate")
    tenant_id, line_id, review_id = tenant.id, line.id, review.id

    response = await client.post(
        f"/review/{review_id}/resolve",
        headers=auth_headers(tenant_id, "buyer", org_id=tenant.auth_org_id),
        json={"action": "confirm_tax", "tax_included": True},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "review_tax_rate_missing"
    async with with_tenant(db, tenant_id):
        status = await db.scalar(select(ReviewItem.status).where(ReviewItem.id == review_id))
        tax_included = await db.scalar(
            select(QuoteLine.tax_included).where(QuoteLine.id == line_id)
        )
    assert status == "open"
    assert tax_included is None


@pytest.mark.asyncio
async def test_confirm_tax_included_with_rate_unblocks_line(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, line, review = await _tax_review(db, "rate")

    response = await client.post(
        f"/review/{review.id}/resolve",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"action": "confirm_tax", "tax_included": True, "tax_rate": "0.1"},
    )

    assert response.status_code == 200
    async with with_tenant(db, tenant.id):
        await normalize_observations(db, {"observation_ids": [str(line.id)]})
        await db.refresh(line)
        assert line.tax_included is True
        assert line.tax_rate == Decimal("0.1")
        assert line.normalization_status == "normalized"
        assert line.normalized_unit_price == Decimal("2.000000")
        reopened = await db.scalar(
            select(ReviewItem).where(ReviewItem.subject_id == line.id, ReviewItem.status == "open")
        )
    assert reopened is None


COVERS = [
    "POST /review/{item_id}/dismiss",
    "POST /review/{item_id}/resolve",
]
