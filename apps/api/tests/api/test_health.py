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


@pytest.mark.asyncio
async def test_probes_absent_from_openapi(client: httpx.AsyncClient) -> None:
    response = await client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/healthz" not in paths
    assert "/readyz" not in paths


COVERS: list[str] = []
