from collections.abc import AsyncIterator
from typing import Any, cast

import httpx
import pytest
import sentry_sdk
from app.ai.errors import ModelUnavailable
from app.config import Settings
from app.errors import Conflict, Unauthenticated
from fastapi import APIRouter, FastAPI
from pydantic import BaseModel
from sqlalchemy.exc import DBAPIError


class _PostgresError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(f"postgres error {sqlstate}")
        self.sqlstate = sqlstate


class _UnitsPayload(BaseModel):
    units_per_pack: int


def _settings(values: dict[str, object]) -> Settings:
    # Environment-derived settings arrive as dynamic keyword values at this boundary.
    return Settings(**cast("dict[str, Any]", values))


def _valid_settings() -> dict[str, object]:
    return {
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


@pytest.fixture
def api_app(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    for name, value in _valid_settings().items():
        monkeypatch.setenv(name, str(value))

    from app.main import create_app  # noqa: PLC0415

    application = create_app(_settings({"_env_file": None, **_valid_settings()}))
    router = APIRouter(prefix="/test")

    @router.get("/conflict")
    async def conflict() -> None:
        raise Conflict("dup")

    @router.post("/validate")
    async def validate(payload: _UnitsPayload) -> _UnitsPayload:
        return payload

    @router.get("/unauthenticated")
    async def unauthenticated() -> None:
        raise Unauthenticated()

    @router.get("/crash")
    async def crash() -> None:
        raise RuntimeError("secret sql")

    @router.get("/model-down")
    async def model_down() -> None:
        raise ModelUnavailable("vertex said 503")

    @router.get("/nul/{sqlstate}")
    async def nul(sqlstate: str) -> None:
        raise DBAPIError("INSERT ...", None, _PostgresError(sqlstate))

    application.include_router(router)
    return application


@pytest.fixture
async def client(api_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=api_app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client


@pytest.mark.asyncio
@pytest.mark.parametrize("sqlstate", ["22021", "22P05"])
async def test_nul_postgres_cannot_store_is_a_422(client: httpx.AsyncClient, sqlstate: str) -> None:
    """A NUL in text or JSONB is the caller's input, whichever schema let it through (#675)."""

    response = await client.get(f"/test/nul/{sqlstate}")

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


@pytest.mark.asyncio
async def test_other_database_errors_stay_500(client: httpx.AsyncClient) -> None:
    response = await client.get("/test/nul/23505")

    assert response.status_code == 500
    assert response.json()["type"] == "internal_error"


@pytest.mark.asyncio
async def test_model_failure_is_a_503_problem(client: httpx.AsyncClient) -> None:
    """A failed model call is the upstream's failure: a typed 503, never a bare 500 (#675)."""

    response = await client.get("/test/model-down")

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "model_unavailable"
    assert "vertex" not in response.text


@pytest.mark.asyncio
async def test_app_error_renders_problem_json(client: httpx.AsyncClient) -> None:
    response = await client.get("/test/conflict")

    assert response.status_code == 409
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "conflict"
    assert response.json()["instance"] == response.headers["x-request-id"]


@pytest.mark.asyncio
async def test_validation_error_422_with_field_errors(client: httpx.AsyncClient) -> None:
    response = await client.post("/test/validate", json={"units_per_pack": "invalid"})
    body = response.json()

    assert response.status_code == 422
    assert body["type"] == "validation_error"
    assert body["errors"][0]["loc"] == ["body", "units_per_pack"]
    assert "input" not in str(body)


@pytest.mark.asyncio
async def test_http_exception_404_unknown_route(client: httpx.AsyncClient) -> None:
    response = await client.get("/nope")
    body = response.json()

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert body["type"] == "about:blank"


@pytest.mark.asyncio
async def test_unauthenticated_sets_www_authenticate(client: httpx.AsyncClient) -> None:
    response = await client.get("/test/unauthenticated")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_unhandled_exception_500_no_leak(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[BaseException] = []

    def capture_exception(exception: BaseException) -> None:
        captured.append(exception)

    monkeypatch.setattr(sentry_sdk, "capture_exception", capture_exception)
    response = await client.get("/test/crash")
    body = response.json()

    assert response.status_code == 500
    assert body["type"] == "internal_error"
    assert body["detail"] == "Unexpected error"
    assert "secret sql" not in response.text
    assert len(captured) == 1


@pytest.mark.asyncio
async def test_unhandled_error_response_has_cors_headers(client: httpx.AsyncClient) -> None:
    """A 500 without CORS headers reads as "Network error" in the browser (#608)."""

    response = await client.get("/test/crash", headers={"Origin": "http://localhost:5173"})

    assert response.status_code == 500
    assert response.json()["type"] == "internal_error"
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.headers["x-request-id"]


@pytest.mark.asyncio
async def test_no_fastapi_default_detail_shape(client: httpx.AsyncClient) -> None:
    responses = [
        await client.get("/test/conflict"),
        await client.post("/test/validate", json={"units_per_pack": "invalid"}),
        await client.get("/nope"),
        await client.get("/test/unauthenticated"),
        await client.get("/test/crash"),
    ]

    allowed = {"type", "title", "status", "detail", "instance", "errors"}
    for response in responses:
        assert set(response.json()).issubset(allowed)


@pytest.mark.asyncio
async def test_openapi_declares_problem_responses(client: httpx.AsyncClient) -> None:
    response = await client.get("/openapi.json")
    schema = response.json()

    assert response.status_code == 200
    for path in schema["paths"].values():
        for operation in path.values():
            responses = operation["responses"]
            assert responses["4XX"]["content"]["application/problem+json"]["schema"] == {
                "$ref": "#/components/schemas/ProblemDetails"
            }
            assert responses["5XX"]["content"]["application/problem+json"]["schema"] == {
                "$ref": "#/components/schemas/ProblemDetails"
            }


COVERS: list[str] = []
