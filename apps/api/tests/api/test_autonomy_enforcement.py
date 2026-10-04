"""Autonomy level enforcement end to end (#260): settings validation, the
send and draft paths, the level-3 auto-draft, and the audit of a change."""

from collections.abc import AsyncIterator, Callable
from typing import Literal
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.platform_flag import GATES_PASSED, PlatformFlag
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.services import negotiations as negotiations_service
from app.services import platform_flags
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tests.api.test_reassess_endpoints import _fixture as counter_fixture
from tests.api.test_send_tool import _fixture as send_fixture


@pytest.fixture(autouse=True)
async def _fresh_flag_cache() -> AsyncIterator[None]:
    platform_flags.reset_cache()
    yield
    platform_flags.reset_cache()


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(name=f"Autonomy {label} {suffix}", auth_org_id=f"autonomy-{label}-{suffix}")
    db.add(tenant)
    await db.flush()
    return tenant


def _headers(
    tenant: Tenant,
    auth_headers: Callable[..., dict[str, str]],
    role: Literal["admin", "buyer"],
) -> dict[str, str]:
    return auth_headers(tenant.id, role, user_id=f"autonomy-{role}", org_id=tenant.auth_org_id)


async def _set_gates(db: AsyncSession) -> None:
    db.add(PlatformFlag(name=GATES_PASSED, value=True, set_by="test", note="test run"))
    await db.flush()
    platform_flags.reset_cache()


async def _set_level(db: AsyncSession, tenant_id: UUID, level: int) -> None:
    async with with_tenant(db, tenant_id):
        await db.execute(
            update(TenantSettings)
            .where(TenantSettings.tenant_id == tenant_id)
            .values(autonomy_level=level)
        )


@pytest.mark.gate
async def test_settings_rejects_3_without_flag_and_accepts_with(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "gates")
    admin = _headers(tenant, auth_headers, "admin")

    rejected = await client.put("/settings", headers=admin, json={"autonomy_level": 3})
    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["type"] == "gates_not_passed"

    policy = await client.get("/policy", headers=admin)
    options = {row["level"]: row for row in policy.json()["autonomy_options"]}
    assert options[3] == {
        "level": 3,
        "label": options[3]["label"],
        "enabled": False,
        "reason": "gates_not_passed",
    }
    assert options[4]["enabled"] is False

    await _set_gates(db)
    accepted = await client.put("/settings", headers=admin, json={"autonomy_level": 3})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["autonomy_level"] == 3
    policy = await client.get("/policy", headers=admin)
    assert policy.json()["autonomy_level"] == 3
    options = {row["level"]: row["enabled"] for row in policy.json()["autonomy_options"]}
    assert options == {0: True, 1: True, 2: True, 3: True, 4: False}

    never = await client.put("/settings", headers=admin, json={"autonomy_level": 4})
    assert never.status_code == 422, never.text


async def test_send_path_honours_level(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant, negotiation, _message, _approval = await send_fixture(db, "level0", autonomy_level=0)
    buyer = auth_headers(tenant.id, "buyer", user_id="send-user-level0", org_id=tenant.auth_org_id)
    # A rolled-back 409 expires every loaded instance; keep the ids as values.
    negotiation_id, tenant_id = negotiation.id, tenant.id

    for path in ("draft", "send"):
        response = await client.post(f"/negotiations/{negotiation_id}/{path}", headers=buyer)
        assert response.status_code == 409, (path, response.text)
        assert response.json()["type"] == "autonomy_level_forbids"

    # Level 3 stored while the gate is down (flag withdrawn later) fails closed.
    await _set_level(db, tenant_id, 3)
    response = await client.post(f"/negotiations/{negotiation_id}/send", headers=buyer)
    assert response.status_code == 409, response.text
    assert response.json()["extensions"]["reason"] == "gates_not_passed"

    await _set_level(db, tenant_id, 1)
    response = await client.post(f"/negotiations/{negotiation_id}/send", headers=buyer)
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "mailto"


async def test_reassess_auto_drafts_next_round_only_at_level_3(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drafted: list[Negotiation] = []

    async def fake_draft_ask(
        session: AsyncSession, negotiation: Negotiation, *args: object, **kwargs: object
    ) -> tuple[Negotiation, NegotiationMessage]:
        drafted.append(negotiation)
        negotiation.state = NegotiationState.ASK_DRAFTED.value
        return negotiation, NegotiationMessage.new(
            tenant_id=negotiation.tenant_id,
            negotiation_id=negotiation.id,
            round=negotiation.round,
            direction="out",
            status="draft",
            body="",
        )

    monkeypatch.setattr(negotiations_service, "draft_ask", fake_draft_ask)

    tenant, negotiation, _ = await counter_fixture(db, "level1")
    async with with_tenant(db, tenant.id):
        db.add(TenantSettings.new(tenant.id))
        await db.flush()
    buyer = auth_headers(tenant.id, "buyer", user_id="reassess-buyer", org_id=tenant.auth_org_id)
    response = await client.post(f"/negotiations/{negotiation.id}/reassess", headers=buyer)
    assert response.status_code == 200, response.text
    assert response.json()["action"] == "ask_again"
    assert response.json()["auto_drafted"] is False
    assert drafted == []

    await _set_gates(db)
    tenant, negotiation, _ = await counter_fixture(db, "level3")
    async with with_tenant(db, tenant.id):
        settings = TenantSettings.new(tenant.id)
        settings.autonomy_level = 3
        db.add(settings)
        await db.flush()
    buyer = auth_headers(tenant.id, "buyer", user_id="reassess-buyer", org_id=tenant.auth_org_id)
    response = await client.post(f"/negotiations/{negotiation.id}/reassess", headers=buyer)
    assert response.status_code == 200, response.text
    assert response.json()["auto_drafted"] is True
    assert response.json()["state"] == NegotiationState.ASK_DRAFTED.value
    assert [row.id for row in drafted] == [negotiation.id]


@pytest.mark.gate
async def test_level_change_audited_admin_only(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "audit")

    forbidden = await client.put(
        "/settings", headers=_headers(tenant, auth_headers, "buyer"), json={"autonomy_level": 0}
    )
    assert forbidden.status_code == 403, forbidden.text

    changed = await client.put(
        "/settings", headers=_headers(tenant, auth_headers, "admin"), json={"autonomy_level": 0}
    )
    assert changed.status_code == 200, changed.text

    async with with_tenant(db, tenant.id):
        rows = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "settings.autonomy_level",
                )
            )
        ).all()
    assert len(rows) == 1
    assert rows[0].before == {"autonomy_level": 1}
    assert rows[0].after == {"autonomy_level": 0}
    assert rows[0].actor_type == "user"


COVERS = [
    "GET /policy",
    "POST /negotiations/{negotiation_id}/reassess",
    "POST /negotiations/{negotiation_id}/send",
    "PUT /settings",
]
