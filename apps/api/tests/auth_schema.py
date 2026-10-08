"""Test stub for Better Auth's auth.member table."""

import asyncio
import concurrent.futures

from app.db.engine import _async_database_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

_STUB_STATEMENTS = [
    # IF NOT EXISTS still races between xdist workers (pg_namespace unique violation);
    # the lock is held until this transaction commits.
    "SELECT pg_advisory_xact_lock(hashtext('tests.auth_schema'))",
    "CREATE SCHEMA IF NOT EXISTS auth",
    """CREATE TABLE IF NOT EXISTS auth.member (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    "organizationId" uuid NOT NULL,
    "userId" uuid NOT NULL,
    role text NOT NULL,
    "createdAt" timestamptz NOT NULL DEFAULT now()
)""",
    'CREATE INDEX IF NOT EXISTS "member_userId_idx" ON auth.member ("userId")',
]


async def ensure_auth_member_stub_async(url: str) -> None:
    engine = create_async_engine(_async_database_url(url), poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            for statement in _STUB_STATEMENTS:
                await conn.execute(text(statement))
    finally:
        await engine.dispose()


def ensure_auth_member_stub(url: str) -> None:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(ensure_auth_member_stub_async(url))
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(lambda: asyncio.run(ensure_auth_member_stub_async(url))).result()
