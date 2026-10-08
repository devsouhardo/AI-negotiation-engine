"""Review item dismissal requires a stated reason."""

from collections.abc import Callable
from uuid import uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.tenant import Tenant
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


COVERS = [
    "POST /review/{item_id}/dismiss",
    "POST /review/{item_id}/resolve",
]
