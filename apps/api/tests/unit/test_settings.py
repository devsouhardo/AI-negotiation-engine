from pathlib import Path
from typing import Any, cast

import pytest
from app.config import Settings, get_settings
from pydantic import ValidationError


def _settings(values: dict[str, object]) -> Settings:
    # Environment-derived settings arrive as dynamic keyword values at this boundary.
    return Settings(**cast("dict[str, Any]", values))


def _valid_settings(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "DATABASE_URL": "postgresql://apron:apron@localhost:5432/apron",
        "DATABASE_URL_POOLED": "postgresql://apron:apron@localhost:6432/apron",
        "DATABASE_URL_TEST": "postgresql://apron:apron@localhost:5432/apron_test",
        "CLERK_JWKS_URL": "https://clerk.example.test/.well-known/jwks.json",
        "CLERK_ISSUER": "https://clerk.example.test",
        "AI_MODEL": "model-from-environment",
        "ENV": "local",
        "APP_BASE_URL": "http://localhost:8000",
        "WEB_BASE_URL": "http://localhost:5173",
    }
    values.update(overrides)
    return values


def test_missing_required_lists_every_missing_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in (
        "DATABASE_URL",
        "DATABASE_URL_POOLED",
        "DATABASE_URL_TEST",
        "CLERK_JWKS_URL",
        "CLERK_ISSUER",
        "AI_MODEL",
        "ENV",
        "APP_BASE_URL",
        "WEB_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ENV", "local")
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()

    with pytest.raises(RuntimeError) as exc_info:
        get_settings()

    message = str(exc_info.value)
    assert "DATABASE_URL" in message
    assert "CLERK_JWKS_URL" in message
    assert "AI_MODEL" in message


def test_env_must_be_known_value() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _settings({"_env_file": None, **_valid_settings(ENV="prod")})

    assert "ENV" in str(exc_info.value)


def test_defaults() -> None:
    settings = _settings({"_env_file": None, **_valid_settings()})

    assert settings.GMAIL_ENABLED is False
    assert settings.LOG_LEVEL == "INFO"
    assert settings.SENTRY_DSN is None


def test_unknown_var_rejected() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _settings({"_env_file": None, **_valid_settings(APRON_FOO=1)})

    assert "APRON_FOO" in str(exc_info.value)
