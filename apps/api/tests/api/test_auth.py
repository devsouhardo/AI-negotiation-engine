"""API authentication and principal resolution tests."""

import base64
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import jwt
import pytest
from app.config import Settings
from app.db.tenant import with_tenant
from app.models.tenant import AppUser, Membership, Role, Tenant
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories import TenantIds


def _claims(  # noqa: PLR0913
    settings: Settings,
    *,
    user_id: str = "user_test",
    org_id: str | None = "org_default",
    org_role: str | None = "member",
    audience: str | None = None,
    expires_at: datetime | None = None,
    name: str | None = "Test User",
    email: str | None = None,
    is_operator: bool = False,
) -> dict[str, object]:
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "sub": user_id,
        "email": email if email is not None else f"{user_id}@example.test",
        "name": name,
        "is_operator": is_operator,
        "iss": settings.AUTH_ISSUER,
        "iat": now,
        "exp": expires_at if expires_at is not None else now + timedelta(minutes=5),
    }
    if org_id is not None:
        claims["org_id"] = org_id
    if org_role is not None:
        claims["org_role"] = org_role
    if audience is not None:
        claims["aud"] = audience
    elif settings.AUTH_AUDIENCE is not None:
        claims["aud"] = settings.AUTH_AUDIENCE
    return claims


def _headers(
    settings: Settings,
    keypair: Ed25519PrivateKey,
    *,
    kid: str = "test-key",
    **overrides: object,
) -> dict[str, str]:
    token = jwt.encode(
        _claims(settings, **cast("dict[str, Any]", overrides)),
        keypair,
        algorithm="EdDSA",
        headers={"kid": kid},
    )
    return {"Authorization": f"Bearer {token}"}


async def _add_tenant(db: AsyncSession, auth_org_id: str) -> Tenant:
    tenant = Tenant.new(name="Test Tenant", auth_org_id=auth_org_id)
    db.add(tenant)
    await db.flush()
    return tenant


@pytest.mark.asyncio
async def test_missing_token_401(client: httpx.AsyncClient) -> None:
    response = await client.get("/me")

    assert response.status_code == 401
    assert response.json()["type"] == "unauthenticated"


@pytest.mark.asyncio
async def test_bad_signature_401(
    client: httpx.AsyncClient,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    headers = auth_headers(TenantIds.first, "buyer")
    token = headers["Authorization"].removeprefix("Bearer ")
    signature = token.rsplit(".", 1)[1]
    replacement = "A" if signature[0] != "A" else "B"
    headers["Authorization"] = f"Bearer {token.rsplit('.', 1)[0]}.{replacement}{signature[1:]}"

    response = await client.get("/me", headers=headers)

    assert response.status_code == 401
    assert response.json()["type"] == "unauthenticated"


@pytest.mark.asyncio
async def test_expired_401(
    client: httpx.AsyncClient,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
) -> None:
    headers = _headers(
        settings,
        test_keypair,
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )

    response = await client.get("/me", headers=headers)

    assert response.status_code == 401
    assert response.json()["type"] == "unauthenticated"


@pytest.mark.asyncio
async def test_wrong_audience_401(
    client: httpx.AsyncClient,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
) -> None:
    headers = _headers(
        settings,
        test_keypair,
        audience="https://wrong.example.test",
    )

    response = await client.get("/me", headers=headers)

    assert response.status_code == 401
    assert response.json()["type"] == "unauthenticated"


@pytest.mark.asyncio
async def test_no_org_claim_403_no_organization(
    client: httpx.AsyncClient,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
) -> None:
    headers = _headers(settings, test_keypair, org_id=None, org_role=None)

    response = await client.get("/me", headers=headers)

    assert response.status_code == 403
    assert response.json()["type"] == "no_organization"


@pytest.mark.asyncio
async def test_unknown_org_403_tenant_not_provisioned(
    client: httpx.AsyncClient,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    response = await client.get(
        "/me",
        headers=auth_headers(TenantIds.first, "buyer"),
    )

    assert response.status_code == 403
    assert response.json()["type"] == "tenant_not_provisioned"


@pytest.mark.asyncio
async def test_owner_and_admin_map_to_admin_member_to_buyer(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
) -> None:
    org_id = "org_role_mapping"
    tenant = await _add_tenant(db, org_id)

    for index, auth_role, expected_role in (
        (1, "owner", Role.ADMIN),
        (2, "admin", Role.ADMIN),
        (3, "member", Role.BUYER),
    ):
        response = await client.get(
            "/me",
            headers=_headers(
                settings,
                test_keypair,
                user_id=f"user_role_{index}",
                org_id=org_id,
                org_role=auth_role,
            ),
        )

        assert response.status_code == 200
        assert response.json()["tenant_id"] == str(tenant.id)
        assert response.json()["role"] == expected_role.value


@pytest.mark.asyncio
async def test_app_user_and_membership_upserted(
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
) -> None:
    org_id = "org_upsert"
    tenant = await _add_tenant(db, org_id)
    first_headers = _headers(
        settings,
        test_keypair,
        user_id="user_upsert",
        org_id=org_id,
        org_role="member",
        email="first@example.test",
        name="First Name",
        is_operator=False,
    )
    second_headers = _headers(
        settings,
        test_keypair,
        user_id="user_upsert",
        org_id=org_id,
        org_role="admin",
        email="updated@example.test",
        name="Updated Name",
        is_operator=True,
    )

    first_response = await client.get("/me", headers=first_headers)
    second_response = await client.get("/me", headers=second_headers)

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    user = await db.scalar(select(AppUser).where(AppUser.auth_user_id == "user_upsert"))
    assert user is not None
    assert user.email == "updated@example.test"
    assert user.name == "Updated Name"
    assert user.is_operator is True
    await db.commit()
    async with with_tenant(db, tenant.id):
        membership = await db.scalar(
            select(Membership).where(
                Membership.tenant_id == tenant.id,
                Membership.user_id == user.id,
            )
        )
    assert membership is not None
    assert membership.role == Role.ADMIN


@pytest.mark.asyncio
async def test_unknown_kid_refetches_jwks_once(
    app: Any,
    client: httpx.AsyncClient,
    db: AsyncSession,
    settings: Settings,
    test_keypair: Ed25519PrivateKey,
) -> None:
    org_id = "org_unknown_kid"
    await _add_tenant(db, org_id)
    public_key = test_keypair.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    jwk = {
        "kty": "OKP",
        "crv": "Ed25519",
        "x": base64.urlsafe_b64encode(public_key).rstrip(b"=").decode("ascii"),
        "use": "sig",
        "alg": "EdDSA",
        "kid": "test-key",
    }
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json={"keys": [jwk]}, request=request)

    app.state.jwks_transport = httpx.MockTransport(handler)
    valid_headers = _headers(
        settings,
        test_keypair,
        user_id="user_unknown_kid",
        org_id=org_id,
        org_role="member",
    )
    unknown_headers = _headers(
        settings,
        test_keypair,
        kid="rotated-key",
        user_id="user_unknown_kid",
        org_id=org_id,
        org_role="member",
    )

    valid_response = await client.get("/me", headers=valid_headers)
    unknown_response = await client.get("/me", headers=unknown_headers)

    assert valid_response.status_code == 200
    assert unknown_response.status_code == 401
    assert len(calls) == 2


COVERS = [
    "GET /me",
]
