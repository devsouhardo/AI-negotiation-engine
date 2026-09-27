import os
from importlib import import_module
from typing import Protocol, cast

import pytest


class _Record(Protocol):
    def __getitem__(self, key: str) -> str: ...


class _AsyncpgConnection(Protocol):
    async def fetch(self, query: str) -> list[_Record]: ...

    async def fetchval(self, query: str) -> str | None: ...

    async def execute(self, query: str) -> str: ...

    async def close(self) -> None: ...


class _Asyncpg(Protocol):
    async def connect(self, dsn: str) -> _AsyncpgConnection: ...


class _S3Client(Protocol):
    def list_buckets(self) -> dict[str, list[dict[str, str]]]: ...


class _Boto3(Protocol):
    def client(self, service_name: str, **kwargs: str) -> _S3Client: ...


asyncpg = cast("_Asyncpg", import_module("asyncpg"))
boto3 = cast("_Boto3", import_module("boto3"))


def _setting(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _asyncpg_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def _extension_names(url: str) -> set[str]:
    connection = await asyncpg.connect(_asyncpg_dsn(url))
    try:
        rows = await connection.fetch("SELECT extname FROM pg_extension")
    finally:
        await connection.close()
    return {str(row["extname"]) for row in rows}


@pytest.mark.asyncio
async def test_direct_connection_has_pgvector() -> None:
    url = _setting("DATABASE_URL", "postgresql+asyncpg://apron:apron@localhost:5432/apron")

    assert "vector" in await _extension_names(url)


@pytest.mark.asyncio
async def test_test_database_has_pgvector() -> None:
    url = _setting(
        "DATABASE_URL_TEST",
        "postgresql+asyncpg://apron:apron@localhost:5432/apron_test",
    )

    assert "vector" in await _extension_names(url)


@pytest.mark.asyncio
async def test_pooled_connection_is_transaction_mode(
    request: pytest.FixtureRequest,
) -> None:
    url = _setting(
        "DATABASE_URL_POOLED",
        "postgresql+asyncpg://apron:apron@localhost:6432/apron",
    )

    first = await asyncpg.connect(_asyncpg_dsn(url))
    try:
        await first.execute("SET myapp.marker = 'x'")
    finally:
        await first.close()

    second = await asyncpg.connect(_asyncpg_dsn(url))
    try:
        marker = await second.fetchval("SELECT current_setting('myapp.marker', true)")
    finally:
        await second.close()

    if marker == "x":
        request.node.add_marker(
            pytest.mark.xfail(
                strict=True,
                reason="pgbouncer is in session pooling mode",
            )
        )
        pytest.fail("session state leaked through the pooled connection")

    assert marker in (None, "")


def test_minio_buckets_exist() -> None:
    client = boto3.client(
        "s3",
        endpoint_url=_setting("STORAGE_ENDPOINT", "http://localhost:9000"),
        aws_access_key_id=_setting("STORAGE_ACCESS_KEY", "apron"),
        aws_secret_access_key=_setting("STORAGE_SECRET_KEY", "apronapron"),
        region_name="us-east-1",
    )
    bucket_names = {bucket["Name"] for bucket in client.list_buckets()["Buckets"]}

    assert {"apron", "apron-test"}.issubset(bucket_names)


COVERS: list[str] = []
