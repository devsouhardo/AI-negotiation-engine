import asyncio
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from app.config import get_settings
from app.db.base import Base
from app.db.engine import _async_database_url
from app.routers import health
from sqlalchemy import Connection, inspect
from sqlalchemy.ext.asyncio import create_async_engine


@pytest.fixture
def alembic_config(monkeypatch: pytest.MonkeyPatch) -> Iterator[Config]:
    database_url = os.environ.get("DATABASE_URL_TEST")
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for migration tests")

    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv(
        "DATABASE_URL_MIGRATE", os.environ.get("DATABASE_URL_TEST_MIGRATE", database_url)
    )
    monkeypatch.setenv("DATABASE_URL_POOLED", database_url)
    monkeypatch.setenv("AUTH_JWKS_URL", "http://auth.example.test/jwks.json")
    monkeypatch.setenv("AUTH_ISSUER", "http://auth.example.test")
    monkeypatch.setenv("AI_MODEL", "migration-test-model")
    monkeypatch.setenv("ENV", "local")
    monkeypatch.setenv("APP_BASE_URL", "http://localhost:8000")
    monkeypatch.setenv("WEB_BASE_URL", "http://localhost:5173")
    get_settings.cache_clear()
    config = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    yield config
    get_settings.cache_clear()


def test_upgrade_head_and_downgrade_base_roundtrip(alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "base")

    async def table_names() -> list[str]:
        settings = get_settings()
        engine = create_async_engine(_async_database_url(str(settings.DATABASE_URL)))
        try:
            async with engine.connect() as connection:
                return await connection.run_sync(
                    lambda sync_connection: inspect(sync_connection).get_table_names()
                )
        finally:
            await engine.dispose()

    assert asyncio.run(table_names()) == ["alembic_version"]


def test_no_pending_autogenerate_diff(alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")

    async def metadata_diff() -> list[tuple[object, ...]]:
        settings = get_settings()
        engine = create_async_engine(_async_database_url(str(settings.DATABASE_URL)))
        try:
            async with engine.connect() as connection:

                def compare(sync_connection: Connection) -> list[tuple[Any, ...]]:
                    migration_context = MigrationContext.configure(sync_connection)
                    differences = compare_metadata(migration_context, Base.metadata)
                    return cast("list[tuple[Any, ...]]", differences)

                return await connection.run_sync(compare)
        finally:
            await engine.dispose()

    assert asyncio.run(metadata_diff()) == []


def test_readyz_uses_shared_engine() -> None:
    assert "asyncpg.connect" not in Path(health.__file__).read_text()
    assert "get_engine" in Path(health.__file__).read_text()


COVERS: list[str] = []
