"""Compare a restored APRON database with its source, then round trip one document.

    verify_restore.py --a <source URL> --b <restored URL> [--no-documents]

Counts rows in every base table of the public and auth schemas in both databases, per
tenant_id where the table has one, and reports every difference. Then takes the newest
document row in A, requires the same row in B with the same storage key and sha256, and
fetches that key from object storage (STORAGE_ENDPOINT, STORAGE_BUCKET, STORAGE_ACCESS_KEY,
STORAGE_SECRET_KEY) to check the bytes hash to it. Exits 0 when everything matches, 1 on any
difference, 2 when a URL's role cannot see every row.

Both URLs must connect as a role that bypasses RLS (the superuser apron): any other role
sees no tenant rows, and two sets of zero counts would falsely match. docs/runbooks/restore.md.
"""

import argparse
import asyncio
import hashlib
import os
import sys
from pathlib import Path

import asyncpg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.integrations.storage import Storage

Counts = dict[tuple[str, str], int]

_TABLES = """
    select t.table_schema, t.table_name,
           exists (select 1 from information_schema.columns c
                   where c.table_schema = t.table_schema and c.table_name = t.table_name
                     and c.column_name = 'tenant_id') as tenant_scoped
    from information_schema.tables t
    where t.table_type = 'BASE TABLE' and t.table_schema in ('public', 'auth')
"""
_NEWEST_DOCUMENT = (
    "select id, storage_key, sha256 from public.document order by created_at desc, id limit 1"
)


def _dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def _counts(connection: asyncpg.Connection) -> Counts:
    """Row counts keyed by (schema.table, tenant id or "all")."""

    counts: Counts = {}
    for schema, table, tenant_scoped in await connection.fetch(_TABLES):
        name = f"{schema}.{table}"
        # Identifiers come from information_schema, quoted; nothing here is user input.
        ref = ".".join('"' + part.replace('"', '""') + '"' for part in (schema, table))
        if tenant_scoped:
            rows = await connection.fetch(
                f"select tenant_id::text, count(*) from {ref} group by 1"  # noqa: S608
            )
            counts[(name, "all")] = sum(row[1] for row in rows)
            counts.update({(name, f"tenant {row[0]}"): row[1] for row in rows})
        else:
            counts[(name, "all")] = await connection.fetchval(f"select count(*) from {ref}")  # noqa: S608
    return counts


def _differences(a: Counts, b: Counts) -> list[str]:
    return [
        f"{name} {scope}: a={a.get((name, scope), 'missing')} b={b.get((name, scope), 'missing')}"
        for name, scope in sorted(a.keys() | b.keys())
        if a.get((name, scope)) != b.get((name, scope))
    ]


def _object_sha256(key: str) -> str:
    storage = Storage(
        os.environ["STORAGE_ENDPOINT"],
        os.environ["STORAGE_BUCKET"],
        os.environ["STORAGE_ACCESS_KEY"],
        os.environ["STORAGE_SECRET_KEY"],
    )
    digest = hashlib.sha256()
    for chunk in storage.open_stream(key):
        digest.update(chunk)
    return digest.hexdigest()


async def _document_round_trip(a: asyncpg.Connection, b: asyncpg.Connection) -> str | None:
    """None when the newest document survives the restore byte for byte, else the failure."""

    document = await a.fetchrow(_NEWEST_DOCUMENT)
    if document is None:
        return "no document in A to round trip (pass --no-documents to skip)"
    restored = await b.fetchrow(
        "select storage_key, sha256 from public.document where id = $1", document["id"]
    )
    if restored is None or tuple(restored) != (document["storage_key"], document["sha256"]):
        return f"document {document['id']} differs in B: a={tuple(document)[1:]} b={restored}"
    actual = await asyncio.to_thread(_object_sha256, document["storage_key"])
    if actual != document["sha256"]:
        return f"object {document['storage_key']} hashes to {actual}, rows say {document['sha256']}"
    return None


async def _sees_every_row(connection: asyncpg.Connection) -> bool:
    return bool(
        await connection.fetchval(
            "select rolsuper or rolbypassrls from pg_roles where rolname = current_user"
        )
    )


async def verify(url_a: str, url_b: str, *, documents: bool) -> int:
    a = await asyncpg.connect(_dsn(url_a))
    try:
        b = await asyncpg.connect(_dsn(url_b))
        try:
            for label, connection in (("a", a), ("b", b)):
                if not await _sees_every_row(connection):
                    print(f"--{label} role is subject to RLS; connect as a superuser such as apron")
                    return 2
            counts_a = await _counts(a)
            differences = _differences(counts_a, await _counts(b))
            failure = await _document_round_trip(a, b) if documents else None
        finally:
            await b.close()
    finally:
        await a.close()

    for line in differences:
        print(line)
    if failure:
        print(failure)
    if differences or failure:
        return 1
    tables = len({name for name, _ in counts_a})
    trip = ", document round trip ok" if documents else ", document round trip skipped"
    print(f"all {tables} tables match{trip}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--a", required=True, help="source database URL")
    parser.add_argument("--b", required=True, help="restored database URL")
    parser.add_argument("--no-documents", action="store_true", help="skip the document check")
    args = parser.parse_args(argv)
    return asyncio.run(verify(args.a, args.b, documents=not args.no_documents))


if __name__ == "__main__":
    raise SystemExit(main())
