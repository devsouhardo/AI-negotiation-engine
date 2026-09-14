"""Shared SQLAlchemy async engine configuration.

Runtime connections use ``DATABASE_URL_POOLED``.  Local development keeps a
small SQLAlchemy pool, while staging and production use ``NullPool`` because
the production database's transaction pooler owns connection pooling.  The asyncpg statement
caches are disabled because pgbouncer transaction pooling can move a logical
connection between backend sessions.
"""

from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import Settings, get_settings


def _async_database_url(url: str) -> str:
    """Ensure a Postgres DSN selects SQLAlchemy's asyncpg dialect."""

    if url.startswith("postgresql://"):
        return f"postgresql+asyncpg://{url.removeprefix('postgresql://')}"
    return url


def create_engine(settings: Settings) -> AsyncEngine:
    """Create the application engine using the pooled runtime DSN."""

    database_url = _async_database_url(str(settings.DATABASE_URL_POOLED))
    connect_args = {
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
        "timeout": 2,
    }
    if settings.ENV == "local":
        return create_async_engine(
            database_url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
            connect_args=connect_args,
        )
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        poolclass=NullPool,
        connect_args=connect_args,
    )


@lru_cache(maxsize=1)
def get_engine() -> AsyncEngine:
    """Return the process-wide runtime engine."""

    return create_engine(get_settings())


def create_migrate_engine(settings: Settings) -> AsyncEngine:
    """Create an engine using the DDL-capable migrate DSN (falls back to ``DATABASE_URL``).

    For administrative tooling that is never reached from a request path --
    Alembic itself, and the Harbor Fresh seed script -- and so may need
    privileges (like deleting append-only evidence rows) the runtime role is
    deliberately denied.
    """

    database_url = _async_database_url(str(settings.DATABASE_URL_MIGRATE or settings.DATABASE_URL))
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        poolclass=NullPool,
        connect_args={
            "statement_cache_size": 0,
            "prepared_statement_cache_size": 0,
            "timeout": 2,
        },
    )


@lru_cache(maxsize=1)
def get_migrate_engine() -> AsyncEngine:
    """Return the process-wide migrate-role engine (see ``create_migrate_engine``)."""

    return create_migrate_engine(get_settings())
