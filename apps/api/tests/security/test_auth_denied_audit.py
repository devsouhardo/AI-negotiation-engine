"""Security tests for permission and role denial auditing (#590).

Exercises the real session pool and RLS via tests/security fixtures to prove
that denial and policy refusal audit records commit independently and survive
exceptions.
"""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from app.auth.deps import require
from app.auth.permissions import Permission
from app.auth.principal import Principal, current_principal
from app.config import Settings
from app.db.engine import get_migrate_engine
from app.db.guard import current_tenant_id, tenant_tables
from app.db.tenant import tenant_session, with_tenant
from app.models.audit import AuditLog
from app.models.negotiation import Negotiation
from app.models.tenant import Tenant
from app.services import denials
from app.services.audit import audit
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession
from tests.api.test_negotiation_create import _fixture
from tests.security.conftest import _sign


@pytest.fixture(autouse=True)
def _clear_denial_dedupe() -> Iterator[None]:
    denials._recent.clear()
    yield
    denials._recent.clear()


async def _tenant_and_user_ids(conn: AsyncConnection) -> tuple[set[UUID], set[UUID]]:
    """The committed ``tenant.id`` and ``app_user.id`` sets right now."""

    tenants = set((await conn.execute(text("SELECT id FROM tenant"))).scalars().all())
    users = set((await conn.execute(text("SELECT id FROM app_user"))).scalars().all())
    return tenants, users


@pytest.fixture(autouse=True)
async def _isolate_committed_rows() -> AsyncIterator[None]:
    """Delete every row this suite commits so none leaks into a later test or run.

    The denial and policy-refusal auditing has to be proven through the real
    session pool, so these tests commit for real: the pre-tenant tests write
    ``tenant_id = NULL`` audit rows, and the rollback and policy-refusal tests
    commit a tenant with its suppliers, quotes, opportunity, negotiation and
    tenant-scoped audit rows. All of it persists (the point of the suite), and
    ``tests/security`` has no downgrade teardown of its own -- its
    ``_migrated_schema`` fixture only upgrades. Without this cleanup the rows
    survive in the shared per-checkout database, and a later ``make test-api``
    run (which reads as the superuser ``apron`` role when ``DATABASE_URL_TEST``
    is unset, so RLS does not hide them) sees the leftovers and fails, e.g.
    ``test_extract_quote_job`` (stray ``supplier_quote``/``quote_line``) and
    ``test_audit_log::test_row_rolls_back_with_failed_transaction`` (stray
    ``audit_log`` rows).

    Capture the committed tenant and user ids before the test, then delete the
    rows for the ones it adds through the superuser migrate engine with the
    append-only trigger and FK checks off (``session_replication_role =
    'replica'``). The statement guard still needs a tenant context set even
    though the superuser bypasses RLS.
    """

    token = current_tenant_id.set(uuid4())  # satisfy the statement guard; superuser bypasses RLS
    try:
        async with get_migrate_engine().connect() as conn:
            tenants_before, users_before = await _tenant_and_user_ids(conn)
    finally:
        current_tenant_id.reset(token)

    yield

    token = current_tenant_id.set(uuid4())
    try:
        async with get_migrate_engine().begin() as conn:
            await conn.execute(text("SET LOCAL session_replication_role = 'replica'"))
            tenants_now, users_now = await _tenant_and_user_ids(conn)
            new_tenants = list(tenants_now - tenants_before)
            new_users = list(users_now - users_before)
            if new_tenants:
                for table in sorted(tenant_tables()):
                    # Table names are the app's own ORM metadata
                    # (guard.tenant_tables), never user input, so S608 is a
                    # false positive here.
                    await conn.execute(
                        text(f'DELETE FROM "{table}" WHERE tenant_id = ANY(:ids)'),  # noqa: S608
                        {"ids": new_tenants},
                    )
                await conn.execute(
                    text("DELETE FROM tenant WHERE id = ANY(:ids)"), {"ids": new_tenants}
                )
            if new_users:
                await conn.execute(
                    text("DELETE FROM app_user WHERE id = ANY(:ids)"), {"ids": new_users}
                )
            await conn.execute(text("DELETE FROM audit_log WHERE tenant_id IS NULL"))
    finally:
        current_tenant_id.reset(token)


def _sign_no_org(
    settings: Settings,
    keypair: Ed25519PrivateKey,
    *,
    role: str = "member",
    user_id: str,
) -> dict[str, str]:
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "sub": user_id,
        "email": f"{user_id}@example.test",
        "name": "No Org User",
        "org_role": "admin" if role == "admin" else "member",
        "is_operator": False,
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "iss": settings.AUTH_ISSUER,
    }
    if settings.AUTH_AUDIENCE is not None:
        claims["aud"] = settings.AUTH_AUDIENCE
    token = jwt.encode(claims, keypair, algorithm="EdDSA", headers={"kid": "fuzz-test-key"})
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.gate
@pytest.mark.asyncio
async def test_unprovisioned_org_denial_is_audited(
    security_settings: Settings,
    security_keypair: Ed25519PrivateKey,
    security_jwks_transport: httpx.MockTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.main import create_app  # noqa: PLC0415

    app = create_app(security_settings)
    app.state.jwks_transport = security_jwks_transport
    suffix = uuid4().hex[:8]
    org_id = f"unknown-{suffix}"
    user_id = f"user-{suffix}"

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            headers = _sign(
                security_settings, security_keypair, org_id=org_id, role="member", user_id=user_id
            )
            response = await client.get("/me", headers=headers)
            assert response.status_code == 403
            assert response.json()["type"] == "tenant_not_provisioned"
    finally:
        await app.state.rate_limit_engine.dispose()

    async with AsyncSession(get_migrate_engine(), expire_on_commit=False) as check_db:
        monkeypatch.setenv("ALLOW_UNSCOPED", "1")
        rows = (
            await check_db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "auth.denied",
                    AuditLog.tenant_id.is_(None),
                )
            )
        ).all()
        matching = [r for r in rows if r.after and r.after.get("auth_user_id") == user_id]

    assert len(matching) == 1
    row = matching[0]
    assert row.actor_type == "user"
    assert row.actor_id is None
    assert row.entity_type == "tenant"
    assert row.entity_id is None
    assert row.after == {
        "auth_org_id": org_id,
        "auth_user_id": user_id,
        "route": "GET /me",
        "problem_type": "tenant_not_provisioned",
        "org_role": "member",
    }


@pytest.mark.gate
@pytest.mark.asyncio
async def test_no_organization_denial_is_audited(
    security_settings: Settings,
    security_keypair: Ed25519PrivateKey,
    security_jwks_transport: httpx.MockTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.main import create_app  # noqa: PLC0415

    app = create_app(security_settings)
    app.state.jwks_transport = security_jwks_transport
    suffix = uuid4().hex[:8]
    user_id = f"user-no-org-{suffix}"

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            headers = _sign_no_org(
                security_settings, security_keypair, role="member", user_id=user_id
            )
            response = await client.get("/me", headers=headers)
            assert response.status_code == 403
            assert response.json()["type"] == "no_organization"
    finally:
        await app.state.rate_limit_engine.dispose()

    async with AsyncSession(get_migrate_engine(), expire_on_commit=False) as check_db:
        monkeypatch.setenv("ALLOW_UNSCOPED", "1")
        rows = (
            await check_db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "auth.denied",
                    AuditLog.tenant_id.is_(None),
                )
            )
        ).all()
        matching = [r for r in rows if r.after and r.after.get("auth_user_id") == user_id]

    assert len(matching) == 1
    row = matching[0]
    assert row.actor_type == "user"
    assert row.actor_id is None
    assert row.entity_type == "tenant"
    assert row.entity_id is None
    assert row.after == {
        "auth_org_id": None,
        "auth_user_id": user_id,
        "route": "GET /me",
        "problem_type": "no_organization",
        "org_role": "member",
    }


@pytest.mark.gate
@pytest.mark.asyncio
async def test_audit_row_survives_403_rollback(
    security_settings: Settings,
    security_keypair: Ed25519PrivateKey,
    security_jwks_transport: httpx.MockTransport,
) -> None:
    suffix = uuid4().hex[:8]
    async with AsyncSession(get_migrate_engine(), expire_on_commit=False) as setup_db:
        tenant = Tenant.new(name=f"Rollback {suffix}", auth_org_id=f"rollback-{suffix}")
        setup_db.add(tenant)
        await setup_db.commit()
        tenant_id = tenant.id
        auth_org_id = tenant.auth_org_id

    from app.main import create_app  # noqa: PLC0415

    app = create_app(security_settings)
    app.state.jwks_transport = security_jwks_transport

    router = APIRouter()

    async def marker(
        session: Annotated[AsyncSession, Depends(tenant_session)],
        principal: Annotated[Principal, Depends(current_principal)],
    ) -> AsyncIterator[None]:
        await audit(
            session, action="test.marker", entity_type="test", entity_id=None, actor=principal
        )
        await session.flush()
        yield

    @router.get("/test/probe")
    async def probe(
        _: Annotated[None, Depends(marker)],
        __: Annotated[Principal, Depends(require(Permission.POLICY_WRITE))],
    ) -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(router)

    user_id = f"user-{suffix}"
    headers = _sign(
        security_settings, security_keypair, org_id=auth_org_id, role="member", user_id=user_id
    )

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/test/probe", headers=headers)
            assert response.status_code == 403
    finally:
        await app.state.rate_limit_engine.dispose()

    async with (
        AsyncSession(get_migrate_engine(), expire_on_commit=False) as check_db,
        with_tenant(check_db, tenant_id),
    ):
        markers = (
            await check_db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "test.marker",
                    AuditLog.tenant_id == tenant_id,
                )
            )
        ).all()
        denials = (
            await check_db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "auth.denied",
                    AuditLog.tenant_id == tenant_id,
                )
            )
        ).all()

    # The marker was inside the rolled-back request transaction
    assert len(markers) == 0
    # The denial was written in its own transaction and survived
    assert len(denials) == 1
    assert denials[0].entity_type == "app_user"
    assert denials[0].after == {
        "route": "GET /test/probe",
        "required_permission": "policy.write",
        "role": "buyer",
        "problem_type": "forbidden",
    }


@pytest.mark.gate
@pytest.mark.asyncio
async def test_negotiation_policy_refusal_is_audited(
    security_settings: Settings,
    security_keypair: Ed25519PrivateKey,
    security_jwks_transport: httpx.MockTransport,
) -> None:
    async with AsyncSession(get_migrate_engine(), expire_on_commit=False) as setup_db:
        tenant, opportunity, _ = await _fixture(setup_db, "refusal")
        await setup_db.commit()
        tenant_id = tenant.id
        auth_org_id = tenant.auth_org_id
        opp_id = opportunity.id

    from app.main import create_app  # noqa: PLC0415

    app = create_app(security_settings)
    app.state.jwks_transport = security_jwks_transport

    suffix = uuid4().hex[:8]
    user_id = f"user-neg-{suffix}"
    headers = _sign(
        security_settings, security_keypair, org_id=auth_org_id, role="member", user_id=user_id
    )

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # 1. Create negotiation as buyer
            created = await client.post(f"/opportunities/{opp_id}/negotiate", headers=headers)
            assert created.status_code == 201
            neg_id = UUID(created.json()["id"])

            # 2. Set target outside policy (triggers concession_exceeds_limit)
            target_res = await client.post(
                f"/negotiations/{neg_id}/target",
                headers=headers,
                json={"target_price": "0.400", "walk_away_price": "0.475"},
            )
            assert target_res.status_code == 409
            assert target_res.json()["type"] == "concession_exceeds_limit"
    finally:
        await app.state.rate_limit_engine.dispose()

    async with (
        AsyncSession(get_migrate_engine(), expire_on_commit=False) as check_db,
        with_tenant(check_db, tenant_id),
    ):
        refusals = (
            await check_db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "negotiation.policy_refused",
                    AuditLog.tenant_id == tenant_id,
                )
            )
        ).all()
        neg = await check_db.get(Negotiation, neg_id)
        assert neg is not None
        # Target price write was rolled back with the 409
        assert neg.target_price is None

    assert len(refusals) == 1
    refusal = refusals[0]
    assert refusal.entity_type == "negotiation"
    assert refusal.entity_id == neg_id
    assert refusal.after is not None
    assert refusal.after["problem_type"] == "concession_exceeds_limit"
    assert refusal.after["target_price"] == "0.400"
    assert refusal.after["walk_away_price"] == "0.475"
    assert "violations" in refusal.after
