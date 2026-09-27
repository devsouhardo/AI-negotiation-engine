from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
import jwt
import pytest
from app.config import Settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories import TenantIds


@pytest.mark.asyncio
async def test_rows_do_not_leak_between_tests_a(db: AsyncSession) -> None:
    # TEMPORARY: apron_app has USAGE but not CREATE on schema public (matching
    # production, docs/runbooks/database.md), and DDL on a temporary table
    # still rolls back transactionally like any other statement, so this
    # still proves the fixture's rollback-based isolation.
    await db.execute(text("CREATE TEMPORARY TABLE _harness_probe (id integer PRIMARY KEY)"))
    await db.execute(text("INSERT INTO _harness_probe (id) VALUES (1)"))

    count = await db.scalar(text("SELECT count(*) FROM _harness_probe"))

    assert count == 1


@pytest.mark.asyncio
async def test_rows_do_not_leak_between_tests_b(db: AsyncSession) -> None:
    table_name = await db.scalar(text("SELECT to_regclass('_harness_probe')"))

    assert table_name is None


@pytest.mark.asyncio
async def test_inner_begin_nests_as_savepoint(db: AsyncSession) -> None:
    async with db.begin():
        await db.execute(
            text("CREATE TEMPORARY TABLE _harness_nested_probe (id integer PRIMARY KEY)")
        )
        await db.execute(text("INSERT INTO _harness_nested_probe (id) VALUES (1)"))

    count = await db.scalar(text("SELECT count(*) FROM _harness_nested_probe"))

    assert count == 1


@pytest.mark.asyncio
async def test_auth_headers_token_verifies_against_test_jwks(
    settings: Settings,
    test_keypair: Any,
    auth_headers: Callable[[UUID, str], dict[str, str]],
) -> None:
    token = auth_headers(TenantIds.first, "buyer")["Authorization"].removeprefix("Bearer ")
    claims = jwt.decode(
        token,
        key=test_keypair.public_key(),
        algorithms=["EdDSA"],
        issuer=settings.AUTH_ISSUER,
        audience=settings.AUTH_AUDIENCE,
    )

    assert claims["org_id"] == f"org_{TenantIds.first.hex[:12]}"
    assert claims["org_role"] == "member"


def test_auth_headers_admin_role_maps_to_org_admin(
    settings: Settings,
    auth_headers: Callable[[UUID, str], dict[str, str]],
    test_keypair: Any,
) -> None:
    token = auth_headers(TenantIds.second, "admin")["Authorization"].removeprefix("Bearer ")
    claims = jwt.decode(
        token,
        key=test_keypair.public_key(),
        algorithms=["EdDSA"],
        issuer=settings.AUTH_ISSUER,
        audience=settings.AUTH_AUDIENCE,
    )

    assert claims["org_id"] == f"org_{TenantIds.second.hex[:12]}"
    assert claims["org_role"] == "admin"


@pytest.mark.asyncio
async def test_client_reaches_healthz(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


COVERS: list[str] = []
