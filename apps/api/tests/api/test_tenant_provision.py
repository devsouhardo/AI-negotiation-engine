"""Self-service tenant provisioning for a new Better Auth organization (#503)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from app.config import Settings
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.tenant import Membership, Tenant
from app.models.tenant_settings import TenantSettings
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

COVERS = ["POST /tenant/provision"]

WEEK_ONE = {
    "name": "Fjord Provisions",
    "base_currency": "EUR",
    "region": "eu",
    "retention_days": 90,
}


def _headers(
    settings: Settings,
    keypair: Ed25519PrivateKey,
    *,
    org_id: str | None,
    org_role: str | None = "owner",
    user_id: str | None = None,
) -> dict[str, str]:
    now = datetime.now(UTC)
    sub = user_id if user_id is not None else f"user_{uuid4().hex[:12]}"
    claims: dict[str, object] = {
        "sub": sub,
        "email": f"{sub}@example.test",
        "name": "Owner",
        "is_operator": False,
        "iss": settings.AUTH_ISSUER,
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    if org_id is not None:
        claims["org_id"] = org_id
    if org_role is not None:
        claims["org_role"] = org_role
    if settings.AUTH_AUDIENCE is not None:
        claims["aud"] = settings.AUTH_AUDIENCE
    token = jwt.encode(claims, keypair, algorithm="EdDSA", headers={"kid": "test-key"})
    return {"Authorization": f"Bearer {token}"}


def _org() -> str:
    return f"org_{uuid4().hex[:16]}"


async def _tenant(db: AsyncSession, auth_org_id: str) -> Tenant | None:
    tenant: Tenant | None = await db.scalar(select(Tenant).where(Tenant.auth_org_id == auth_org_id))
    return tenant


@pytest.mark.asyncio
async def test_owner_provisions_tenant_with_week_one_settings(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
) -> None:
    org_id = _org()
    headers = _headers(settings, test_keypair, org_id=org_id)

    response = await client.post("/tenant/provision", headers=headers, json=WEEK_ONE)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["created"] is True
    assert body["name"] == "Fjord Provisions"
    assert body["slug"] == "fjord-provisions"
    assert "ingest_key" not in body
    tenant = await _tenant(db, org_id)
    assert tenant is not None
    assert str(tenant.id) == body["tenant_id"]
    assert len(tenant.ingest_key) >= 20

    me = await client.get("/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["tenant_id"] == str(tenant.id)
    assert me.json()["role"] == "admin"

    read = await client.get("/settings", headers=headers)
    assert read.status_code == 200
    assert read.json()["base_currency"] == "EUR"
    assert read.json()["region"] == "eu"
    assert read.json()["retention_days"] == 90


@pytest.mark.asyncio
async def test_provision_is_idempotent_per_organization(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
) -> None:
    org_id = _org()
    headers = _headers(settings, test_keypair, org_id=org_id, user_id="user_idem")

    first = await client.post("/tenant/provision", headers=headers, json=WEEK_ONE)
    replay = await client.post(
        "/tenant/provision",
        headers=headers,
        json={**WEEK_ONE, "base_currency": "USD", "region": "us", "retention_days": 400},
    )

    assert first.status_code == 201, first.text
    assert replay.status_code == 200, replay.text
    assert replay.json()["created"] is False
    assert replay.json()["tenant_id"] == first.json()["tenant_id"]
    count = await db.scalar(
        select(func.count()).select_from(Tenant).where(Tenant.auth_org_id == org_id)
    )
    assert count == 1
    tenant_id = UUID(first.json()["tenant_id"])
    await db.commit()  # with_tenant opens its own transaction
    async with with_tenant(db, tenant_id):
        stored = await db.scalar(
            select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
        )
        memberships = await db.scalar(
            select(func.count()).select_from(Membership).where(Membership.tenant_id == tenant_id)
        )
    assert stored is not None
    # A replay never rewrites the week-one choices; later changes go through PUT /settings.
    assert (stored.base_currency, stored.region, stored.retention_days) == ("EUR", "eu", 90)
    assert memberships == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("org_role", ["admin", "member"])
async def test_only_the_owner_can_provision(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
    org_role: str,
) -> None:
    org_id = _org()

    response = await client.post(
        "/tenant/provision",
        headers=_headers(settings, test_keypair, org_id=org_id, org_role=org_role),
        json=WEEK_ONE,
    )

    assert response.status_code == 403
    assert await _tenant(db, org_id) is None


@pytest.mark.asyncio
async def test_provision_without_organization_403(
    client: httpx.AsyncClient,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
) -> None:
    response = await client.post(
        "/tenant/provision",
        headers=_headers(settings, test_keypair, org_id=None, org_role=None),
        json=WEEK_ONE,
    )

    assert response.status_code == 403
    assert response.json()["type"] == "no_organization"


@pytest.mark.asyncio
async def test_provision_requires_a_verified_token(client: httpx.AsyncClient) -> None:
    response = await client.post("/tenant/provision", json=WEEK_ONE)

    assert response.status_code == 401
    assert response.json()["type"] == "unauthenticated"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra",
    [{"auth_org_id": "org_someone_else"}, {"tenant_id": str(uuid4())}, {"slug": "chosen"}],
)
async def test_tenant_identity_never_comes_from_the_body(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
    extra: dict[str, str],
) -> None:
    org_id = _org()

    response = await client.post(
        "/tenant/provision",
        headers=_headers(settings, test_keypair, org_id=org_id),
        json={**WEEK_ONE, **extra},
    )

    assert response.status_code == 422
    assert await _tenant(db, org_id) is None
    assert await _tenant(db, "org_someone_else") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "patch",
    [
        {"base_currency": "EURO"},
        {"region": "ap"},
        {"retention_days": 29},
        {"name": "   "},
    ],
)
async def test_invalid_week_one_settings_422_and_nothing_written(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
    patch: dict[str, object],
) -> None:
    org_id = _org()

    response = await client.post(
        "/tenant/provision",
        headers=_headers(settings, test_keypair, org_id=org_id),
        json={**WEEK_ONE, **patch},
    )

    assert response.status_code == 422
    assert await _tenant(db, org_id) is None


@pytest.mark.asyncio
async def test_slug_taken_by_another_tenant_gets_a_suffix(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
) -> None:
    db.add(Tenant.new(name="Fjord Provisions", auth_org_id=_org()))
    await db.flush()
    org_id = _org()

    response = await client.post(
        "/tenant/provision",
        headers=_headers(settings, test_keypair, org_id=org_id),
        json=WEEK_ONE,
    )

    assert response.status_code == 201, response.text
    slug = response.json()["slug"]
    assert slug.startswith("fjord-provisions-")
    assert slug != "fjord-provisions"


@pytest.mark.asyncio
async def test_provisioning_is_audited_without_the_ingest_key(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
) -> None:
    org_id = _org()
    headers = _headers(settings, test_keypair, org_id=org_id)

    first = await client.post("/tenant/provision", headers=headers, json=WEEK_ONE)
    await client.post("/tenant/provision", headers=headers, json=WEEK_ONE)

    tenant_id = UUID(first.json()["tenant_id"])
    async with with_tenant(db, tenant_id):
        rows = list(
            (
                await db.scalars(
                    select(AuditLog)
                    .where(AuditLog.tenant_id == tenant_id)
                    .order_by(AuditLog.created_at, AuditLog.id)
                )
            ).all()
        )
    actions = [row.action for row in rows]
    assert actions.count("tenant.provision") == 1
    assert actions.count("tenant.provision.replay") == 1
    assert "tenant_settings.update" in actions
    created = next(row for row in rows if row.action == "tenant.provision")
    assert created.actor_type == "user"
    assert created.entity_id == tenant_id
    assert created.after is not None
    assert created.after["auth_org_id"] == org_id
    assert created.after["base_currency"] == "EUR"
    assert "ingest_key" not in created.after
