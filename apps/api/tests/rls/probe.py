"""An ordinary database role, the only way to prove an RLS policy really filters.

Postgres unconditionally exempts superusers and ``BYPASSRLS`` roles from row
level security, and the local dev and CI role (``apron``) is a bootstrap
superuser. An isolation assertion made as ``apron`` therefore passes even when
the policy does nothing at all, so every test that claims to prove isolation
connects as this ``NOSUPERUSER NOBYPASSRLS`` role instead.

The role is created and dropped per test module; connections go straight through
asyncpg so nothing here trips the application's tenant-context guard.
"""

import asyncpg
from app.db.engine import _async_database_url
from sqlalchemy.engine import make_url

from tests.conftest import checkout_slug

ROLE = f"rls_probe_{checkout_slug()}"  # per checkout: roles are cluster-wide
PASSWORD = "rls-probe-local-only"  # noqa: S105 -- local test-only role, never a real secret

__all__ = [
    "PASSWORD",
    "ROLE",
    "admin_connection",
    "create_probe_role",
    "drop_probe_role",
    "probe_url",
]


def probe_url(database_url: str) -> str:
    """``database_url`` with the probe role's credentials and the asyncpg dialect."""

    url = make_url(_async_database_url(database_url)).set(username=ROLE, password=PASSWORD)
    return url.render_as_string(hide_password=False)


async def admin_connection(database_url: str) -> asyncpg.Connection:
    """A raw asyncpg connection as the owning role."""

    url = make_url(database_url)
    return await asyncpg.connect(
        host=url.host,
        port=url.port,
        user=url.username,
        password=url.password,
        database=url.database,
    )


async def create_probe_role(database_url: str) -> None:
    """Create or reset the probe role and grant it DML on every table."""

    connection = await admin_connection(database_url)
    try:
        options = f"LOGIN PASSWORD '{PASSWORD}' NOSUPERUSER NOBYPASSRLS"
        await connection.execute(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{ROLE}') THEN
                    CREATE ROLE {ROLE} {options};
                ELSE
                    ALTER ROLE {ROLE} WITH {options};
                END IF;
            END
            $$;
            """
        )
        await connection.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {ROLE}"
        )
    finally:
        await connection.close()


async def drop_probe_role(database_url: str) -> None:
    """Revoke and drop the probe role."""

    connection = await admin_connection(database_url)
    try:
        await connection.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {ROLE}")
        await connection.execute(f"DROP ROLE IF EXISTS {ROLE}")
    finally:
        await connection.close()
