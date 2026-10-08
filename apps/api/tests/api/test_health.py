from collections.abc import AsyncIterator
from typing import Any, cast

import httpx
import pytest
from app.config import Settings
from fastapi import FastAPI


def _settings(values: dict[str, object]) -> Settings:
    # Environment-derived settings arrive as dynamic keyword values at this boundary.
    return Settings(**cast("dict[str, Any]", values))


def _valid_settings(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "DATABASE_URL": "postgresql://apron:apron@localhost:5432/apron_test",
        "DATABASE_URL_POOLED": "postgresql://apron:apron@localhost:6432/apron",
        "DATABASE_URL_TEST": "postgresql://apron:apron@localhost:5432/apron_test",
        "AUTH_JWKS_URL": "http://auth.example.test/.well-known/jwks.json",
        "AUTH_ISSUER": "http://auth.example.test",
        "AI_MODEL": "model-from-environment",
        "ENV": "local",
        "APP_BASE_URL": "http://localhost:8000",
        "WEB_BASE_URL": "http://localhost:5173",
    }
    values.update(overrides)
    return values


@pytest.fixture
def api_app(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    for name, value in _valid_settings().items():
        monkeypatch.setenv(name, str(value))

    from app.main import create_app  # noqa: PLC0415

    return create_app(_settings({"_env_file": None, **_valid_settings()}))


@pytest.fixture
async def client(api_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client


@pytest.mark.asyncio
async def test_healthz_200(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_readyz_200_when_db_up(
    client: httpx.AsyncClient,
) -> None:
    from app.db.engine import get_engine  # noqa: PLC0415

    class FakeConnection:
        async def __aenter__(self) -> "FakeConnection":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def execute(self, statement: object) -> None:
            assert str(statement) == "SELECT 1"

    class FakeEngine:
        def connect(self) -> FakeConnection:
            return FakeConnection()

    fake_engine = FakeEngine()

    def fake_get_engine() -> FakeEngine:
        return fake_engine

    application = cast("FastAPI", cast("httpx.ASGITransport", client._transport).app)
    application.dependency_overrides[get_engine] = fake_get_engine
    response = await client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


@pytest.mark.asyncio
async def test_readyz_503_when_db_down(
    client: httpx.AsyncClient,
) -> None:
    from app.db.engine import get_engine  # noqa: PLC0415

    class FakeEngine:
        def connect(self) -> None:
            raise ConnectionRefusedError("database is not listening")

    fake_engine = FakeEngine()

    def fake_get_engine() -> FakeEngine:
        return fake_engine

    application = cast("FastAPI", cast("httpx.ASGITransport", client._transport).app)
    application.dependency_overrides[get_engine] = fake_get_engine
    response = await client.get("/readyz")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "unreachable"}


class _UpEngine:
    class _Connection:
        async def __aenter__(self) -> "_UpEngine._Connection":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def execute(self, statement: object) -> None:
            return None

    def connect(self) -> "_UpEngine._Connection":
        return self._Connection()


class _Storage:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    def head(self, key: str) -> None:
        if self.error is not None:
            raise self.error


def _deep_app(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    *,
    storage: _Storage,
    jwks_status: int,
) -> None:
    from app.db.engine import get_engine  # noqa: PLC0415
    from app.routers import health  # noqa: PLC0415

    application = cast("FastAPI", cast("httpx.ASGITransport", client._transport).app)
    application.dependency_overrides[get_engine] = _UpEngine
    application.state.jwks_transport = httpx.MockTransport(
        lambda request: httpx.Response(jwks_status, json={"keys": []})
    )
    monkeypatch.setattr(health, "get_storage", lambda settings: storage)


@pytest.mark.asyncio
async def test_readyz_deep_checks_storage_and_auth(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The external monitor asks for storage and the auth service too (#658)."""

    _deep_app(client, monkeypatch, storage=_Storage(), jwks_status=200)

    shallow = await client.get("/readyz")
    deep = await client.get("/readyz?deep=1")

    assert shallow.json() == {"status": "ok", "database": "ok"}
    assert deep.status_code == 200
    assert deep.json() == {"status": "ok", "database": "ok", "storage": "ok", "auth": "ok"}


@pytest.mark.asyncio
async def test_readyz_deep_503_names_what_is_down(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _deep_app(client, monkeypatch, storage=_Storage(RuntimeError("403")), jwks_status=502)

    response = await client.get("/readyz?deep=1")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "database": "ok",
        "storage": "unreachable",
        "auth": "unreachable",
    }


@pytest.mark.asyncio
async def test_probes_absent_from_openapi(client: httpx.AsyncClient) -> None:
    response = await client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/healthz" not in paths
    assert "/readyz" not in paths


COVERS: list[str] = []
