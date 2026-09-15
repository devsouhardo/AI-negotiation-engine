"""Statement guard: a tenant-scoped table may only be reached inside ``with_tenant``.

Every table carrying ``tenant_id`` is protected by a row-level-security policy
that reads ``current_setting('app.tenant_id')``.  A statement that reaches such
a table without that setting is a bug either way: as an ordinary role it
silently returns nothing, and as a superuser (which Postgres exempts from RLS)
it silently returns *everything*.  This guard turns both into a loud
``TenantContextMissing`` instead.

``app.db.tenant.with_tenant`` is the only thing that sets the context.  Alembic
migrations and the seed script legitimately run before any tenant exists and
set ``ALLOW_UNSCOPED=1`` to bypass the guard; nothing serving a request may.
"""

import os
import re
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from sqlalchemy import event
from sqlalchemy.engine import Engine

import app.models  # noqa: F401  -- populates Base.metadata before the first statement
from app.db.base import Base

__all__ = [
    "TenantContextMissing",
    "assert_tenant_context",
    "current_tenant_id",
    "install_tenant_guard",
    "tenant_tables",
]

current_tenant_id: ContextVar[UUID | None] = ContextVar("current_tenant_id", default=None)

# Shipped inside the package: the runtime image has no repo checkout.
_EXEMPTIONS_PATH = Path(__file__).with_name("rls_exempt.txt")
_EXEMPTION_FIELDS = 2

# The keywords Postgres puts in front of a table name in DML. Matching on these
# rather than on the bare name keeps DDL ("ALTER TABLE membership ...",
# "CREATE POLICY ... ON membership") and string literals out of the guard.
_TABLE_REFERENCE = re.compile(
    r"\b(?:from|join|into|update)\s+"
    r'(?:only\s+)?(?:"?[a-z_][a-z0-9_$]*"?\.)?'
    r'"?([a-z_][a-z0-9_$]*)"?',
    re.IGNORECASE,
)


class TenantContextMissing(RuntimeError):  # noqa: N818 -- names come from issue 015
    """A statement touched a tenant-scoped table outside ``with_tenant``."""


@lru_cache(maxsize=8)
def _tenant_tables(table_count: int) -> frozenset[str]:
    del table_count  # only the cache key: recompute when a model module is imported
    return frozenset(name for name, table in Base.metadata.tables.items() if "tenant_id" in table.c)


def tenant_tables() -> frozenset[str]:
    """Mapped table names that carry a ``tenant_id`` column."""

    return _tenant_tables(len(Base.metadata.tables))


@lru_cache(maxsize=1)
def exempt_tenant_tables() -> frozenset[str]:
    """Return tenant-column tables intentionally usable without tenant context."""

    if not _EXEMPTIONS_PATH.exists():
        return frozenset()
    tables: set[str] = set()
    for raw_line in _EXEMPTIONS_PATH.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split(maxsplit=1)
        if len(fields) == _EXEMPTION_FIELDS and fields[1].strip():
            tables.add(fields[0])
    return frozenset(tables)


def assert_tenant_context(statement: str) -> None:
    """Raise when ``statement`` reads or writes a tenant table with no context set."""

    if current_tenant_id.get() is not None or os.environ.get("ALLOW_UNSCOPED") == "1":
        return
    protected = tenant_tables() - exempt_tenant_tables()
    for referenced in _TABLE_REFERENCE.findall(statement):
        if referenced.lower() in protected:
            raise TenantContextMissing(
                f"{referenced} is tenant-scoped: run the query inside with_tenant()"
            )


def _before_cursor_execute(conn: object, cursor: object, statement: str, *rest: object) -> None:
    """SQLAlchemy ``before_cursor_execute``: parameters, context and executemany go unused."""

    del conn, cursor, rest
    assert_tenant_context(statement)


def install_tenant_guard() -> None:
    """Attach the guard to every engine in this process. Idempotent."""

    if not event.contains(Engine, "before_cursor_execute", _before_cursor_execute):
        event.listen(Engine, "before_cursor_execute", _before_cursor_execute)
