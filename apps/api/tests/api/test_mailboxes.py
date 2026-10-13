"""Mailbox connection endpoint tests against a recorded Nylas."""

from collections.abc import AsyncIterator, Callable
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.session import get_session
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.mailbox import MailboxConnection, MailboxStatus
from app.models.tenant import Tenant
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.factories import TenantIds
from tests.rls.probe import create_probe_role, drop_probe_role, probe_url

GRANT = "grant-harbor-1"
FOLDERS = [
    {"id": "INBOX", "name": "Inbox"},
    {"id": "Label_9", "name": "Supplier quotes"},
]


def _nylas_handler(
    *,
    token: dict[str, Any] | None = None,
    status: int = 200,
) -> Callable[[httpx.Request], httpx.Response]:
    """Serve the small slice of Nylas these endpoints touch."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v3/connect/token":
            if status != 200:
                return httpx.Response(status, text="nylas rejected the code")
            return httpx.Response(
                200,
                json=token
                or {"grant_id": GRANT, "email": "Buyer@Harborfresh.test", "provider": "google"},
            )
        if path.endswith("/folders"):
            return httpx.Response(200, json={"data": FOLDERS})
        if request.method == "DELETE":
            return httpx.Response(200, json={"request_id": "r1"})
        return httpx.Response(404, text=f"unexpected {path}")

    return handler


@pytest.fixture
def nylas_settings(settings: Settings) -> Settings:
    """Settings with the Nylas feature flag on and credentials present."""

    return settings.model_copy(
        update={
            "NYLAS_ENABLED": True,
            "NYLAS_CLIENT_ID": "client-test",
            "NYLAS_API_KEY": settings.NYLAS_API_KEY or SecretStr("nyk_test"),
        }
    )


def _build_app(
    settings: Settings,
    db: AsyncSession,
    jwks_transport: httpx.MockTransport,
    handler: Callable[[httpx.Request], httpx.Response],
) -> FastAPI:
    from app.main import create_app  # noqa: PLC0415

    application = create_app(settings)
    application.dependency_overrides[get_session] = lambda: db
    application.state.jwks_transport = jwks_transport
    application.state.nylas_transport = httpx.MockTransport(handler)
    return application


@pytest.fixture
async def nylas_app(
    nylas_settings: Settings,
    db: AsyncSession,
    jwks_transport: httpx.MockTransport,
) -> AsyncIterator[FastAPI]:
    """An app with Nylas enabled and a recorded Nylas behind it."""

    application = _build_app(nylas_settings, db, jwks_transport, _nylas_handler())
    try:
        yield application
    finally:
        application.dependency_overrides.clear()


@pytest.fixture
async def nylas_client_app(nylas_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=nylas_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client


@pytest.fixture(scope="module", autouse=True)
async def _probe_role(settings: Settings, engine: AsyncEngine) -> AsyncIterator[None]:
    """Use an ordinary role for the cross-tenant isolation proof."""

    del engine
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for mailbox RLS tests")
    await create_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))
    try:
        yield
    finally:
        await drop_probe_role(str(settings.DATABASE_URL_TEST_MIGRATE or database_url))


@pytest.fixture
async def probe_engine(settings: Settings, _probe_role: None) -> AsyncIterator[AsyncEngine]:
    """Connect as NOSUPERUSER/NOBYPASSRLS so RLS actually applies."""

    del _probe_role
    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for mailbox RLS tests")
    async_engine = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield async_engine
    finally:
        await async_engine.dispose()


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Mailbox {label}",
        slug=f"mailbox-{label}",
        auth_org_id=f"org-mailbox-{label}",
        ingest_key=f"mailbox-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


async def _connect(
    client: httpx.AsyncClient,
    headers: dict[str, str],
) -> httpx.Response:
    return await client.post("/mailboxes/callback", headers=headers, json={"code": "code-1"})


@pytest.mark.asyncio
async def test_routes_404_feature_disabled_when_flag_off(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "off", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await client.post("/mailboxes/connect", headers=headers, json={"provider": "google"})

    assert response.status_code == 404
    assert response.json()["type"] == "feature_disabled"


@pytest.mark.asyncio
async def test_list_mailboxes_says_sync_is_off_when_nylas_disabled(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """#797: the list answers 200 and says sync is off, so the screens know before Connect."""

    tenant = await _tenant(db, "disabled-list", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await client.get("/mailboxes", headers=headers)

    assert response.status_code == 200
    assert response.json() == {"sync_enabled": False, "items": []}


@pytest.mark.asyncio
async def test_list_mailboxes_says_sync_is_on_when_nylas_is_configured(
    nylas_client_app: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "enabled-list", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await nylas_client_app.get("/mailboxes", headers=headers)

    assert response.status_code == 200
    assert response.json() == {"sync_enabled": True, "items": []}


@pytest.mark.asyncio
async def test_connect_returns_hosted_auth_url(
    nylas_client_app: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "connect", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await nylas_client_app.post(
        "/mailboxes/connect", headers=headers, json={"provider": "google"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["auth_url"].startswith("https://api.us.nylas.com/v3/connect/auth?")
    assert body["state"] in body["auth_url"]
    assert body["redirect_uri"].endswith("/integrations/mailbox/callback")


@pytest.mark.asyncio
async def test_buyer_cannot_connect_a_mailbox(
    nylas_client_app: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "role", TenantIds.first)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    response = await nylas_client_app.post(
        "/mailboxes/connect", headers=headers, json={"provider": "google"}
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_callback_creates_connection_and_audits(
    nylas_client_app: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "callback", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await _connect(nylas_client_app, headers)

    assert response.status_code == 201
    body = response.json()
    assert body["provider"] == "google"
    assert body["email_address"] == "buyer@harborfresh.test"
    assert body["status"] == MailboxStatus.CONNECTED.value
    assert body["folder_id"] is None
    # The grant is a capability handle for the whole mailbox. It never leaves
    # the database, so it must not appear in an API response.
    assert "grant_id" not in body

    async with with_tenant(db, tenant.id) as scoped:
        actions = (
            await scoped.scalars(
                select(AuditLog.action).where(AuditLog.entity_type == "mailbox_connection")
            )
        ).all()
        external_calls = (
            await scoped.scalars(
                select(AuditLog.id).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "external_call",
                )
            )
        ).all()
    assert "mailbox.connect" in actions
    assert len(external_calls) == 1


@pytest.mark.asyncio
async def test_callback_tenant_comes_from_the_token_not_the_payload(
    nylas_client_app: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "tokentenant", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    response = await _connect(nylas_client_app, headers)

    assert response.status_code == 201
    assert response.json()["tenant_id"] == str(tenant.id)


@pytest.mark.asyncio
async def test_reconnecting_the_same_grant_reuses_the_row(
    nylas_client_app: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "reconnect", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)

    first = await _connect(nylas_client_app, headers)
    second = await _connect(nylas_client_app, headers)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    async with with_tenant(db, tenant.id) as scoped:
        rows = (await scoped.scalars(select(MailboxConnection))).all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_set_folder_records_the_choice_and_resets_the_cursor(
    nylas_client_app: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "folder", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    created = await _connect(nylas_client_app, headers)
    mailbox_id = created.json()["id"]

    async with with_tenant(db, tenant.id) as scoped:
        mailbox = await scoped.get(MailboxConnection, UUID(mailbox_id))
        assert mailbox is not None
        mailbox.cursor = "stale-page-token"
        await scoped.flush()

    response = await nylas_client_app.patch(
        f"/mailboxes/{mailbox_id}", headers=headers, json={"folder_id": "Label_9"}
    )

    assert response.status_code == 200
    assert response.json()["folder_name"] == "Supplier quotes"
    async with with_tenant(db, tenant.id) as scoped:
        refreshed = await scoped.get(MailboxConnection, UUID(mailbox_id))
    assert refreshed is not None
    assert refreshed.cursor is None


@pytest.mark.asyncio
async def test_set_folder_rejects_a_folder_the_mailbox_does_not_have(
    nylas_client_app: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "badfolder", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    created = await _connect(nylas_client_app, headers)

    response = await nylas_client_app.patch(
        f"/mailboxes/{created.json()['id']}",
        headers=headers,
        json={"folder_id": "Label_does_not_exist"},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_disconnect_revokes_and_marks_the_row(
    nylas_client_app: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "disconnect", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    created = await _connect(nylas_client_app, headers)

    response = await nylas_client_app.delete(f"/mailboxes/{created.json()['id']}", headers=headers)

    assert response.status_code == 204
    async with with_tenant(db, tenant.id) as scoped:
        mailbox = await scoped.get(MailboxConnection, UUID(created.json()["id"]))
    assert mailbox is not None
    assert mailbox.status == MailboxStatus.REVOKED.value


@pytest.mark.asyncio
async def test_nylas_failure_becomes_a_502_problem(
    nylas_settings: Settings,
    db: AsyncSession,
    jwks_transport: httpx.MockTransport,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "upstream", TenantIds.first)
    headers = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    application = _build_app(nylas_settings, db, jwks_transport, _nylas_handler(status=500))
    transport = httpx.ASGITransport(app=application)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as failing:
        response = await _connect(failing, headers)

    assert response.status_code == 502
    assert response.json()["type"] == "upstream_error"


@pytest.mark.asyncio
async def test_another_tenant_cannot_see_the_connection(
    nylas_client_app: httpx.AsyncClient,
    nylas_app: FastAPI,
    engine: AsyncEngine,
    probe_engine: AsyncEngine,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    token = uuid4().hex[:10]
    owner = Tenant.new(
        f"Mailbox Cross A {token}",
        f"org-mailbox-cross-a-{token}",
        slug=f"mailbox-cross-a-{token}",
    )
    other = Tenant.new(
        f"Mailbox Cross B {token}",
        f"org-mailbox-cross-b-{token}",
        slug=f"mailbox-cross-b-{token}",
    )
    async with AsyncSession(bind=engine, expire_on_commit=False) as admin:
        admin.add_all((owner, other))
        await admin.commit()

    # The default test role is a superuser, which Postgres exempts from RLS.
    # Only the probe role proves the policy, not the WHERE clause, is the guard.
    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        original_override = nylas_app.dependency_overrides[get_session]
        nylas_app.dependency_overrides[get_session] = lambda: probe
        try:
            created = await _connect(
                nylas_client_app, auth_headers(owner.id, "admin", org_id=owner.auth_org_id)
            )
            response = await nylas_client_app.get(
                "/mailboxes",
                headers=auth_headers(other.id, "admin", org_id=other.auth_org_id),
            )
        finally:
            nylas_app.dependency_overrides[get_session] = original_override

    assert created.status_code == 201
    assert response.status_code == 200
    assert response.json()["items"] == []


@pytest.mark.asyncio
async def test_rls_policy_exists(db: AsyncSession) -> None:
    policies = {
        row[0]
        for row in (
            await db.execute(
                text("SELECT policyname FROM pg_policies WHERE tablename = 'mailbox_connection'")
            )
        ).all()
    }

    assert "mailbox_connection_tenant_isolation" in policies


COVERS = [
    "DELETE /mailboxes/{mailbox_id}",
    "GET /mailboxes",
    "PATCH /mailboxes/{mailbox_id}",
    "POST /mailboxes/callback",
    "POST /mailboxes/connect",
]
