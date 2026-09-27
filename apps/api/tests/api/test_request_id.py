import re
from collections.abc import AsyncIterator
from typing import Any, cast

import httpx
import pytest
from app.config import Settings
from fastapi import FastAPI
from structlog.testing import capture_logs


def _settings(values: dict[str, object]) -> Settings:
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
async def test_generated_id_echoed_when_absent(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    request_id = response.headers["x-request-id"]
    assert response.status_code == 200
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", request_id)


@pytest.mark.asyncio
async def test_valid_client_id_is_kept(client: httpx.AsyncClient) -> None:
    with capture_logs() as events:
        response = await client.get("/healthz", headers={"X-Request-Id": "web-abc.123"})

    assert response.headers["x-request-id"] == "web-abc.123"
    assert any(event.get("request_id") == "web-abc.123" for event in events) is False

    with capture_logs() as events:
        response = await client.get("/version", headers={"X-Request-Id": "web-abc.123"})

    assert response.headers["x-request-id"] == "web-abc.123"
    assert any(event.get("request_id") == "web-abc.123" for event in events)


@pytest.mark.asyncio
async def test_invalid_client_id_is_replaced(client: httpx.AsyncClient) -> None:
    for value in ("x" * 200, "has space"):
        response = await client.get("/healthz", headers={"X-Request-Id": value})

        request_id = response.headers["x-request-id"]
        assert request_id != value
        assert re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", request_id
        )


@pytest.mark.asyncio
async def test_access_log_excludes_probes(client: httpx.AsyncClient) -> None:
    with capture_logs() as events:
        response = await client.get("/healthz")

    assert response.status_code == 200
    assert not any(event.get("path") == "/healthz" for event in events)


@pytest.mark.asyncio
async def test_access_log_has_duration_and_status(client: httpx.AsyncClient) -> None:
    with capture_logs() as events:
        response = await client.get("/not-found?token=secret")

    assert response.status_code == 404
    access_event = next(event for event in events if event.get("path") == "/not-found")
    assert access_event["method"] == "GET"
    assert access_event["status"] == 404
    assert isinstance(access_event["duration_ms"], float)
    assert "?" not in str(access_event["path"])


COVERS = [
    "GET /version",
]
