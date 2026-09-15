#!/usr/bin/env python3
"""Fail when a public tenant table is missing its isolation policy.

The checker deliberately inspects PostgreSQL's catalogs instead of parsing
migrations.  That makes the database, rather than migration source text, the
source of truth for this production gate.
"""

# This is a command-line checker, so its user-facing output intentionally uses
# print rather than the application's structured logging.
# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import asyncpg

if TYPE_CHECKING:
    from collections.abc import Sequence

try:
    import psycopg
except ModuleNotFoundError:  # pragma: no cover - used only by minimal local installs
    psycopg = None  # type: ignore[assignment]


_EXEMPTIONS_PATH = Path(__file__).resolve().parents[1] / "apps" / "api" / "app" / "db" / "rls_exempt.txt"
_EXEMPTION_FIELDS = 2
_CHECK_SQL = """
WITH tenant_tables AS (
    SELECT DISTINCT table_name
    FROM information_schema.columns
    WHERE table_schema = 'public' AND column_name = 'tenant_id'
)
SELECT
    tenant_tables.table_name,
    cls.relrowsecurity,
    cls.relforcerowsecurity,
    policy.policyname,
    policy.qual
FROM tenant_tables
JOIN pg_class AS cls
  ON cls.relname = tenant_tables.table_name
JOIN pg_namespace AS namespace
  ON namespace.oid = cls.relnamespace AND namespace.nspname = 'public'
LEFT JOIN pg_policies AS policy
  ON policy.schemaname = 'public'
 AND policy.tablename = tenant_tables.table_name
 AND policy.policyname = tenant_tables.table_name || '_tenant_isolation'
ORDER BY tenant_tables.table_name
"""


@dataclass(frozen=True)
class TableStatus:
    """Catalog state relevant to one tenant-scoped table."""

    name: str
    rls_enabled: bool
    rls_forced: bool
    policy_name: str | None
    policy_qual: str | None

    @property
    def policy_qual_is_scoped(self) -> bool:
        return bool(self.policy_qual and "app.tenant_id" in self.policy_qual)

    @property
    def failures(self) -> tuple[str, ...]:
        failures: list[str] = []
        if not self.rls_enabled:
            failures.append("RLS not enabled")
        if not self.rls_forced:
            failures.append("RLS not forced")
        if self.policy_name is None:
            failures.append("missing policy")
        elif not self.policy_qual_is_scoped:
            failures.append("policy qual missing app.tenant_id")
        return tuple(failures)


def _connection_url(url: str) -> str:
    """Convert the SQLAlchemy async URL used by the app to a driver URL."""

    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


def _load_exemptions(path: Path) -> tuple[frozenset[str], tuple[str, ...]]:
    """Read exact table exemptions and report malformed entries.

    A missing file intentionally means no exemptions.  Entries use the form
    ``table_name  reason``; whitespace between the two fields is flexible so
    the file remains easy to edit by hand.
    """

    if not path.exists():
        return frozenset(), ()

    exemptions: set[str] = set()
    errors: list[str] = []
    for line_number, raw_line in enumerate(path.read_text().splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split(maxsplit=1)
        if len(fields) != _EXEMPTION_FIELDS or not fields[1].strip():
            errors.append(f"{path}:{line_number}: exemption requires a table name and reason")
            continue
        exemptions.add(fields[0])
    return frozenset(exemptions), tuple(errors)


def _rows_to_statuses(rows: Sequence[Sequence[object]]) -> tuple[TableStatus, ...]:
    statuses: list[TableStatus] = []
    for row in rows:
        name, rls_enabled, rls_forced, policy_name, policy_qual = row
        statuses.append(
            TableStatus(
                name=str(name),
                rls_enabled=bool(rls_enabled),
                rls_forced=bool(rls_forced),
                policy_name=str(policy_name) if policy_name is not None else None,
                policy_qual=str(policy_qual) if policy_qual is not None else None,
            )
        )
    return tuple(statuses)


def _query_with_psycopg(database_url: str) -> tuple[TableStatus, ...]:
    if psycopg is None:
        raise RuntimeError("psycopg is not installed")
    with (
        psycopg.connect(_connection_url(database_url)) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(_CHECK_SQL)
        rows = cursor.fetchall()
    return _rows_to_statuses(rows)


async def _query_with_asyncpg(database_url: str) -> tuple[TableStatus, ...]:
    # psycopg is the preferred synchronous driver.  asyncpg is already an API
    # dependency, so retain a synchronous CLI fallback for local checkouts that
    # have not installed optional script tooling yet.
    connection = await asyncpg.connect(_connection_url(database_url))
    try:
        rows = await connection.fetch(_CHECK_SQL)
    finally:
        await connection.close()
    return _rows_to_statuses([tuple(row) for row in rows])


def _query_database(database_url: str) -> tuple[TableStatus, ...]:
    if psycopg is not None:
        return _query_with_psycopg(database_url)
    return asyncio.run(_query_with_asyncpg(database_url))


def _print_failures(statuses: Sequence[TableStatus], exemptions: frozenset[str]) -> None:
    print("RLS check failed:")
    for status in statuses:
        if status.name in exemptions:
            continue
        failures = ", ".join(status.failures)
        if failures:
            print(f"- {status.name}: {failures}; fix: call enable_tenant_rls in the migration")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the check and return a process exit status."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--exempt-file",
        type=Path,
        default=_EXEMPTIONS_PATH,
        help="path to the exact-name exemption list",
    )
    args = parser.parse_args(argv)

    exemptions, exemption_errors = _load_exemptions(args.exempt_file)
    if exemption_errors:
        print("RLS check failed:", file=sys.stderr)
        for error in exemption_errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        print("RLS check: database connection failed: DATABASE_URL is not set", file=sys.stderr)
        return 2

    try:
        statuses = _query_database(database_url)
    except Exception as error:
        print(f"RLS check: database connection failed: {error}", file=sys.stderr)
        return 2

    failing = [status for status in statuses if status.name not in exemptions and status.failures]
    exempt_count = sum(status.name in exemptions for status in statuses)
    if failing:
        _print_failures(statuses, exemptions)
        return 1

    print(f"RLS check: {len(statuses) - exempt_count} tables protected, {exempt_count} exempt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
