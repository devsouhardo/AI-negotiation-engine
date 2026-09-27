"""Tests for deterministic OpenAPI export and the version route."""

# The command and script path are fixed by this test, not user input.
# ruff: noqa: S603, S607

import json
import re
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from app.config import Settings
from fastapi import FastAPI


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

    return create_app(Settings(**cast("dict[str, Any]", {"_env_file": None, **_valid_settings()})))


@pytest.fixture
async def version_client(api_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client


def test_export_script_is_deterministic() -> None:
    api_root = Path(__file__).resolve().parents[2]
    script = api_root / "scripts" / "export_openapi.py"

    first = subprocess.run(
        ["uv", "run", "python", str(script)],
        cwd=api_root,
        check=True,
        capture_output=True,
    )
    second = subprocess.run(
        ["uv", "run", "python", str(script)],
        cwd=api_root,
        check=True,
        capture_output=True,
    )

    assert first.stdout == second.stdout
    assert first.stdout.endswith(b"\n")
    json.loads(first.stdout)


async def test_version_route(version_client: httpx.AsyncClient) -> None:
    response = await version_client.get("/version")

    assert response.status_code == 200
    payload = response.json()
    assert re.fullmatch(r"\d+\.\d+\.\d+", payload["version"])


COVERS = [
    "GET /version",
]
