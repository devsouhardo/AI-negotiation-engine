"""verify_restore.py against two real throwaway databases and a real object store."""

import asyncio
import hashlib
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from app.integrations.storage import Storage
from botocore.exceptions import EndpointConnectionError  # type: ignore[import-untyped]

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import verify_restore  # type: ignore[import-not-found]

_DATABASES = ("verify_restore_a", "verify_restore_b")
_TENANT = uuid4()
_DOCUMENT = uuid4()
_KEY = f"t/{_TENANT}/doc/verify-restore/invoice.pdf"
_BODY = b"%PDF-1.4 restore drill"


def _admin_url() -> str:
    url = (
        os.environ.get("DATABASE_URL_TEST_MIGRATE")
        or os.environ.get("DATABASE_URL_TEST")
        or "postgresql://apron:apron@localhost:5432/apron_test"
    )
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


def _url(database: str) -> str:
    return _admin_url().rsplit("/", 1)[0] + f"/{database}"


async def _create() -> None:
    admin = await asyncpg.connect(_admin_url())
    try:
        for name in _DATABASES:
            await admin.execute(f"DROP DATABASE IF EXISTS {name}")
            await admin.execute(f"CREATE DATABASE {name}")
    finally:
        await admin.close()
    for name in _DATABASES:
        connection = await asyncpg.connect(_url(name))
        try:
            await connection.execute(
                "CREATE TABLE document (id uuid PRIMARY KEY, tenant_id uuid, storage_key text,"
                " sha256 text, created_at timestamptz DEFAULT now());"
                "CREATE TABLE supplier (id serial PRIMARY KEY, tenant_id uuid);"
                "CREATE TABLE fx_rate (id serial PRIMARY KEY)"
            )
            await connection.execute(
                "INSERT INTO document (id, tenant_id, storage_key, sha256) VALUES ($1, $2, $3, $4)",
                _DOCUMENT,
                _TENANT,
                _KEY,
                hashlib.sha256(_BODY).hexdigest(),
            )
            await connection.execute("INSERT INTO fx_rate DEFAULT VALUES")
            await connection.executemany(
                "INSERT INTO supplier (tenant_id) VALUES ($1)", [(_TENANT,), (_TENANT,)]
            )
        finally:
            await connection.close()


async def _drop() -> None:
    admin = await asyncpg.connect(_admin_url())
    try:
        for name in _DATABASES:
            await admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    finally:
        await admin.close()


async def _execute(database: str, sql: str) -> None:
    connection = await asyncpg.connect(_url(database))
    try:
        await connection.execute(sql)
    finally:
        await connection.close()


@pytest.fixture(autouse=True)
def databases(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    endpoint = os.environ.get("STORAGE_ENDPOINT") or "http://localhost:9000"
    bucket = os.environ.get("STORAGE_BUCKET") or "apron-test"
    access_key = os.environ.get("STORAGE_ACCESS_KEY") or "apron"
    secret_key = os.environ.get("STORAGE_SECRET_KEY") or "apronapron"
    for name, value in {
        "STORAGE_ENDPOINT": endpoint,
        "STORAGE_BUCKET": bucket,
        "STORAGE_ACCESS_KEY": access_key,
        "STORAGE_SECRET_KEY": secret_key,
    }.items():
        monkeypatch.setenv(name, value)
    try:
        asyncio.run(_create())
        Storage(endpoint, bucket, access_key, secret_key).put_bytes(_KEY, _BODY, "application/pdf")
    except (OSError, asyncpg.PostgresError, EndpointConnectionError) as error:
        pytest.skip(f"test database or object store is unavailable: {error}")
    try:
        yield
    finally:
        asyncio.run(_drop())


def test_identical_copies_pass(capsys: pytest.CaptureFixture[str]) -> None:
    assert verify_restore.main(["--a", _url(_DATABASES[0]), "--b", _url(_DATABASES[1])]) == 0
    assert "all 3 tables match, document round trip ok" in capsys.readouterr().out


def test_one_deleted_row_in_the_restored_copy_fails(capsys: pytest.CaptureFixture[str]) -> None:
    asyncio.run(_execute(_DATABASES[1], "DELETE FROM supplier WHERE id = 1"))

    assert verify_restore.main(["--a", _url(_DATABASES[0]), "--b", _url(_DATABASES[1])]) == 1
    assert f"public.supplier tenant {_TENANT}: a=2 b=1" in capsys.readouterr().out
