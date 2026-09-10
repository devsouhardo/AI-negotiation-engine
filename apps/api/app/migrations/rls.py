"""The one way a migration protects a tenant table.

Every table with a ``tenant_id`` column gets its policy in the same revision
that creates it, through this helper, so the policy is never hand written and
never forgotten:

    op.create_table(
        "supplier",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        ...
    )
    enable_tenant_rls(op, "supplier")

and the matching downgrade calls ``disable_tenant_rls(op, "supplier")`` before
dropping the table.

The policy compares ``tenant_id`` against the transaction-local
``app.tenant_id`` that ``app.db.tenant.with_tenant`` sets.  It is fail closed
in both directions: with no setting the comparison is NULL, and NULL matches
no row, so an unscoped query returns nothing rather than everything.
``FORCE ROW LEVEL SECURITY`` extends that to the table owner, which is the
role that runs migrations.
"""

import re
from typing import Any, Protocol

from sqlalchemy.sql import quoted_name
from sqlalchemy.sql.expression import Executable

__all__ = ["MigrationOps", "disable_tenant_rls", "enable_tenant_rls", "policy_name"]


class MigrationOps(Protocol):
    """Alembic's ``op`` proxy module, or an ``Operations`` instance."""

    def execute(
        self,
        sqltext: Executable | str,
        *,
        execution_options: dict[str, Any] | None = None,
    ) -> None: ...


_TABLE_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")

# NULLIF, not a bare cast: current_setting(..., true) is NULL only while the
# setting has never been touched in the session. Once a transaction has set it,
# a later transaction on the same server connection sees '' instead, and ''::uuid
# raises rather than matching nothing. pgbouncer runs DISCARD ALL between
# checkouts (infra/pgbouncer/pgbouncer.ini), direct connections do not.
_TENANT_MATCH = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def _validated(table: str) -> quoted_name:
    if not _TABLE_NAME.match(table):
        raise ValueError(f"invalid table name: {table!r}")
    return quoted_name(table, quote=True)


def policy_name(table: str) -> str:
    """Name of the single isolation policy on ``table``."""

    return f"{_validated(table)}_tenant_isolation"


def enable_tenant_rls(op: MigrationOps, table: str) -> None:
    """Turn on row-level security for ``table`` and install its isolation policy."""

    name = _validated(table)
    policy = policy_name(table)
    op.execute(f'ALTER TABLE "{name}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{name}" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY "{policy}" ON "{name}" USING ({_TENANT_MATCH}) WITH CHECK ({_TENANT_MATCH})'
    )


def disable_tenant_rls(op: MigrationOps, table: str) -> None:
    """Undo ``enable_tenant_rls``, for the downgrade half of a revision."""

    name = _validated(table)
    policy = policy_name(table)
    op.execute(f'DROP POLICY IF EXISTS "{policy}" ON "{name}"')
    op.execute(f'ALTER TABLE "{name}" NO FORCE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{name}" DISABLE ROW LEVEL SECURITY')
