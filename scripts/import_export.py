#!/usr/bin/env python3
"""Restore JSONL members from a tenant export into an existing tenant.

Run with the API environment and project dependencies, for example:
``uv run --project apps/api python scripts/import_export.py export.zip --tenant-id <uuid>``.
The destination tenant must already exist.  Global users are intentionally not
restored because they belong to the authentication service, not the tenant
archive.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
from typing import TYPE_CHECKING
from uuid import UUID
import zipfile

import asyncpg

if TYPE_CHECKING:
    from collections.abc import Sequence


def _quote_identifier(identifier: str) -> str:
    """Quote an identifier after validating it came from mapped metadata."""

    if not identifier.replace("_", "").isalnum() or not identifier[0].isalpha():
        raise ValueError(f"invalid SQL identifier: {identifier!r}")
    return '"' + identifier.replace('"', '""') + '"'


def _connection_url() -> str:
    value = os.environ.get("DATABASE_URL")
    if not value:
        raise RuntimeError("DATABASE_URL is required")
    return value.replace("postgresql+asyncpg://", "postgresql://", 1)


async def _restore(archive_path: Path, destination_tenant: UUID) -> int:
    archive = zipfile.ZipFile(archive_path)
    with archive:
        manifest = json.loads(archive.read("manifest.json"))
        source_value = manifest.get("tenant_id")
        source_tenant = UUID(source_value) if isinstance(source_value, str) else None
        if source_tenant is None:
            raise ValueError("manifest has no tenant_id")

        table_members = {
            name.removeprefix("tables/").removesuffix(".jsonl"): name
            for name in archive.namelist()
            if name.startswith("tables/") and name.endswith(".jsonl")
        }
        connection = await asyncpg.connect(_connection_url())
        try:
            async with connection.transaction():
                await connection.execute(
                    "SELECT set_config('app.tenant_id', $1, true)", str(destination_tenant)
                )
                table_names = set(table_members)
                table_order = await connection.fetch(
                    """
                    SELECT tc.table_name, ccu.table_name AS referenced_table
                    FROM information_schema.table_constraints AS tc
                    JOIN information_schema.constraint_column_usage AS ccu
                      ON ccu.constraint_schema = tc.constraint_schema
                     AND ccu.constraint_name = tc.constraint_name
                     AND ccu.table_schema = tc.table_schema
                    WHERE tc.constraint_type = 'FOREIGN KEY'
                      AND tc.table_schema = 'public'
                      AND tc.table_name = ANY($1::text[])
                      AND ccu.table_name = ANY($1::text[])
                    """,
                    list(table_names),
                )
                dependencies = {name: set() for name in table_names}
                for constraint in table_order:
                    source = str(constraint["table_name"])
                    target = str(constraint["referenced_table"])
                    if source != target:
                        dependencies[source].add(target)
                ordered_tables: list[str] = []
                remaining = set(table_names)
                while remaining:
                    ready = sorted(name for name in remaining if not dependencies[name])
                    if not ready:
                        ready = sorted(remaining)
                    ordered_tables.extend(ready)
                    for name in ready:
                        remaining.remove(name)
                    for pending in remaining:
                        dependencies[pending].difference_update(ready)
                restored = 0
                for table_name in ordered_tables:
                    member = table_members[table_name]
                    rows = [
                        json.loads(line)
                        for line in archive.read(member).decode("utf-8").splitlines()
                        if line
                    ]
                    if not rows:
                        continue
                    columns = await connection.fetch(
                        """
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = $1
                          AND is_generated = 'NEVER'
                        ORDER BY ordinal_position
                        """,
                        table_name,
                    )
                    names = [str(column["column_name"]) for column in columns]
                    quoted_table = _quote_identifier(table_name)
                    quoted_columns = ", ".join(_quote_identifier(name) for name in names)
                    selected_columns = ", ".join(_quote_identifier(name) for name in names)
                    statement = (
                        f"INSERT INTO public.{quoted_table} ({quoted_columns}) "
                        f"SELECT {selected_columns} FROM json_populate_record "
                        f"(NULL::public.{quoted_table}, $1::json) ON CONFLICT DO NOTHING"
                    )
                    for row in rows:
                        if row.get("tenant_id") == str(source_tenant):
                            row["tenant_id"] = str(destination_tenant)
                        await connection.execute(statement, json.dumps(row))
                        restored += 1
        finally:
            await connection.close()
    return restored


def main(arguments: Sequence[str] | None = None) -> int:
    """Restore an archive and print the number of rows attempted."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--tenant-id", required=True, type=UUID, dest="tenant_id")
    args = parser.parse_args(arguments)
    restored = asyncio.run(_restore(args.archive, args.tenant_id))
    print(f"restored {restored} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
