"""Negotiation guards tied to the opportunity it came from (#623)."""

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

import httpx
from app.db.tenant import with_tenant
from app.models.negotiation import NegotiationState
from app.models.opportunity import Opportunity
from sqlalchemy.ext.asyncio import AsyncSession

from tests.api.test_approvals import (
    _draft_message,
    _owner_user_id,
    _price_claims,
    _real_pipeline_negotiation,
    _tenant,
)


async def test_submit_blocked_after_baseline_change(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "baseline-changed")
    owner_id = await _owner_user_id(client, tenant, auth_headers)
    negotiation, _ = await _real_pipeline_negotiation(
        db, tenant, owner_id, quoted_price=Decimal("52"), target_price=Decimal("50")
    )
    async with with_tenant(db, tenant.id):
        negotiation.state = NegotiationState.ASK_DRAFTED.value
        opportunity = await db.get(Opportunity, negotiation.opportunity_id)
        assert opportunity is not None
        opportunity.baseline_changed_at = datetime.now(UTC)
        await db.flush()
    await _draft_message(db, negotiation, claims=_price_claims("52"))

    response = await client.post(
        f"/negotiations/{negotiation.id}/submit",
        headers=auth_headers(tenant.id, "buyer", user_id="requester", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 409
    assert response.json()["type"] == "baseline_changed"


COVERS = ["POST /negotiations/{negotiation_id}/submit"]
