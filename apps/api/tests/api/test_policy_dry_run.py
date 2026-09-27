"""POST /policy/dry-run (#263): unsaved limits against every open ask, nothing persisted."""

from collections.abc import Callable
from decimal import Decimal

import httpx
from app.db.tenant import with_tenant
from app.models.negotiation import NegotiationState
from app.models.supplier import Supplier
from app.services.policy import get_or_create_policy
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from tests.api.test_send_tool import _fixture as negotiation_fixture


async def test_dry_run_reports_the_ask_failing_a_lower_concession_limit(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    # target 0.455 against reference 0.488 is a 6.76% ask (the mock's "6.8%").
    tenant, negotiation, _message, _approval = await negotiation_fixture(
        db, "dryrun", state=NegotiationState.ASK_DRAFTED
    )
    negotiation_id, tenant_id = negotiation.id, tenant.id
    async with with_tenant(db, tenant_id):
        await db.execute(
            update(Supplier).where(Supplier.id == negotiation.supplier_id).values(score=74)
        )
    headers = auth_headers(tenant.id, "buyer", user_id="dry-run-buyer", org_id=tenant.auth_org_id)

    failing = await client.post(
        "/policy/dry-run", json={"max_concession_pct": "5"}, headers=headers
    )
    assert failing.status_code == 200, failing.text
    rows = failing.json()
    assert [row["negotiation_id"] for row in rows] == [str(negotiation_id)]
    row = rows[0]
    assert row["ok"] is False
    assert row["concession_pct"] == "6.76"
    assert [violation["code"] for violation in row["violations"]] == ["concession_exceeds_limit"]
    assert row["supplier_name"] == "Acme Supply"
    assert row["item_name"] == "Widget"

    passing = await client.post(
        "/policy/dry-run", json={"max_concession_pct": "12"}, headers=headers
    )
    assert passing.json()[0]["ok"] is True
    assert passing.json()[0]["violations"] == []

    # Nothing was saved: the stored policy still carries its default limit.
    async with with_tenant(db, tenant_id):
        policy = await get_or_create_policy(db, tenant_id)
    assert policy.max_concession_pct == Decimal("12")


COVERS = [
    "POST /policy/dry-run",
]
