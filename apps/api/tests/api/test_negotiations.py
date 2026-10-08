"""Negotiation guards tied to the opportunity it came from (#623)."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import httpx
from app.ai.provider import Provider
from app.config import get_settings
from app.db.tenant import tenant_session, with_tenant
from app.models.negotiation import NegotiationState
from app.models.opportunity import Opportunity
from app.routers.negotiations import get_provider
from fastapi import Depends, FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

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


async def test_draft_ask_timeout_returns_problem(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """A hung model call ends at the request deadline as a 504 problem (#654)."""

    async def hang(**kwargs: object) -> object:
        await asyncio.sleep(10)
        return None

    hanging = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=hang)))
    short = get_settings().model_copy(update={"AI_REQUEST_TIMEOUT_SECONDS": 0.05})
    session_dep = Depends(tenant_session)

    def hanging_provider(session: AsyncSession = session_dep) -> Provider:
        return Provider(
            short,
            client=cast("genai.Client", hanging),
            session=session,
            cassette_mode="off",
            call_kind="request",
        )

    app.dependency_overrides[get_provider] = hanging_provider
    tenant, negotiation, _ = await _setup(db, "timeout")

    response = await client.post(
        f"/negotiations/{negotiation.id}/draft",
        headers=_headers(tenant, auth_headers, user_id="draft-timeout"),
    )

    assert response.status_code == 504
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "model_timeout"


COVERS = ["POST /negotiations/{negotiation_id}/submit"]
