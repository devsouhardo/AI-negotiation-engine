"""Integration tests for the repository-level tenant RLS check."""

import asyncio
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import asyncpg
import pytest

ROOT = Path(__file__).parents[4]
sys.path.insert(0, str(ROOT / "scripts"))
import check_rls  # type: ignore[import-not-found]  # noqa: E402, I001


_TABLE = "tmp.bad"


def _database_url() -> str:
    return os.environ.get(
        "DATABASE_URL_TEST", "postgresql://apron:apron@localhost:5432/apron_test"
    ).replace("postgresql+asyncpg://", "postgresql://", 1)


async def _create_table() -> None:
    connection = await asyncpg.connect(_database_url())
    try:
        await connection.execute(f'DROP TABLE IF EXISTS "{_TABLE}"')
        await connection.execute(f'CREATE TABLE "{_TABLE}" (tenant_id uuid)')
    finally:
        await connection.close()


async def _drop_table() -> None:
    connection = await asyncpg.connect(_database_url())
    try:
        await connection.execute(f'DROP TABLE IF EXISTS "{_TABLE}"')
    finally:
        await connection.close()


@pytest.fixture(autouse=True)
def temporary_table(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    try:
        asyncio.run(_create_table())
    except (OSError, asyncpg.PostgresError) as error:
        pytest.skip(f"DATABASE_URL_TEST is unavailable: {error}")
    monkeypatch.setenv("DATABASE_URL", _database_url())
    try:
        yield
    finally:
        asyncio.run(_drop_table())


async def _execute(statements: list[str]) -> None:
    connection = await asyncpg.connect(_database_url())
    try:
        for statement in statements:
            await connection.execute(statement)
    finally:
        await connection.close()


def _protect(*, force: bool = True, using: str | None = None) -> None:
    expression = using or "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"
    asyncio.run(
        _execute(
            [
                f'ALTER TABLE "{_TABLE}" ENABLE ROW LEVEL SECURITY',
                *([f'ALTER TABLE "{_TABLE}" FORCE ROW LEVEL SECURITY'] if force else []),
                f'CREATE POLICY "{_TABLE}_tenant_isolation" ON "{_TABLE}"'
                + f" USING ({expression})"
                + f" WITH CHECK ({expression})",
            ]
        )
    )


def test_unprotected_table_fails_with_reason(capsys: pytest.CaptureFixture[str]) -> None:
    assert check_rls.main([]) == 1
    output = capsys.readouterr().out
    assert _TABLE in output
    assert "missing policy" in output


def test_protected_table_passes(capsys: pytest.CaptureFixture[str]) -> None:
    _protect()
    assert check_rls.main([]) == 0
    assert "RLS check:" in capsys.readouterr().out


def test_forced_flag_required(capsys: pytest.CaptureFixture[str]) -> None:
    _protect(force=False)
    assert check_rls.main([]) == 1
    assert "not forced" in capsys.readouterr().out


def test_exempt_table_skipped_with_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exemptions = tmp_path / "rls_exempt.txt"
    exemptions.write_text(f"{_TABLE}  temporary test table\n")
    assert check_rls.main(["--exempt-file", str(exemptions)]) == 0
    assert "1 exempt" in capsys.readouterr().out


def test_exempt_without_reason_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    exemptions = tmp_path / "rls_exempt.txt"
    exemptions.write_text(f"{_TABLE}\n")
    assert check_rls.main(["--exempt-file", str(exemptions)]) == 1
    assert "reason" in capsys.readouterr().err


def test_policy_qual_must_reference_app_tenant_id(capsys: pytest.CaptureFixture[str]) -> None:
    _protect(using="true")
    assert check_rls.main([]) == 1
    output = capsys.readouterr().out
    assert _TABLE in output
    assert "app.tenant_id" in output
