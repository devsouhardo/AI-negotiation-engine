"""Negotiation guards tied to the opportunity it came from (#623)."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import httpx
import pytest
from app.ai.provider import Provider
from app.config import get_settings
from app.db.tenant import with_tenant
from app.jobs import draft_ask as draft_ask_job
from app.models.negotiation import NegotiationState
from app.models.opportunity import Opportunity
from sqlalchemy.ext.asyncio import AsyncSession

from tests.api.drafting import post_draft
from tests.api.test_approvals import (
    _draft_message,
    _owner_user_id,
    _price_claims,
    _real_pipeline_negotiation,
    _tenant,
)
from tests.api.test_draft_endpoint import _headers, _setup

if TYPE_CHECKING:
    from google import genai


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


async def test_draft_ask_timeout_leaves_a_draft_error(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hung model call ends at the deadline (#654), and the buyer reads why on the
    negotiation instead of waiting on a request (#754)."""

    async def hang(**kwargs: object) -> object:
        await asyncio.sleep(10)
        return None

    hanging = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=hang)))
    short = get_settings().model_copy(update={"AI_REQUEST_TIMEOUT_SECONDS": 0.05})

    def hanging_provider(session: AsyncSession) -> Provider:
        return Provider(
            short,
            client=cast("genai.Client", hanging),
            session=session,
            cassette_mode="off",
            call_kind="request",
        )

    monkeypatch.setattr(draft_ask_job, "_provider", hanging_provider)
    tenant, negotiation, _ = await _setup(db, "timeout")
    headers = _headers(tenant, auth_headers, user_id="draft-timeout")

    response = await post_draft(client, db, negotiation.id, headers=headers)

    assert response.status_code == 409
    assert "took too long" in response.json()["detail"]
    detail = (await client.get(f"/negotiations/{negotiation.id}", headers=headers)).json()
    assert detail["drafting"] is False
    assert detail["state"] == NegotiationState.TARGET_SET.value


COVERS = ["POST /negotiations/{negotiation_id}/submit"]
