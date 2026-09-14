"""Let a NULL-tenant audit_log row be visible to the write that just made it.

Phase 3 of the RLS role gap fix (docs/audits/closed-issue-audit-fix-roadmap-2026-09.md)
proved this by finally running the suite through a real NOSUPERUSER NOBYPASSRLS
role instead of the superuser apron, which unconditionally bypasses RLS and had
masked it since 0194 landed.

0194 widened ``audit_log_tenant_isolation``'s ``WITH CHECK`` to accept a
NULL ``tenant_id`` row when no ambient tenant context is open, but left the
``USING`` clause (the read side) untouched. SQLAlchemy's ORM issues
``INSERT ... RETURNING`` to read back server-generated columns such as
``created_at``, and Postgres evaluates ``RETURNING`` against the same
``USING`` policy that gates an ordinary read: if the just-inserted row is not
visible under ``USING``, Postgres raises the same "new row violates row-level
security policy" error as a failed ``WITH CHECK``, even though the insert
itself was permitted. A NULL-tenant row was never visible under the old
``USING`` clause (``tenant_id = current_setting(...)::uuid`` is never true
against NULL), so a global job's own audit write could never complete.

The fix mirrors the WITH CHECK's NULL branch: a NULL-tenant row is visible
only when no ambient tenant context is set, so an ordinary tenant-scoped read
(which always sets a real ``app.tenant_id``) still cannot see it, matching
0194's original design intent -- only an unscoped, system-level read (or the
write's own RETURNING) can see a global row.

Revision ID: 0195_audit_log_global_visible
Revises: 0194_audit_log_tenant_nullable
Create Date: 2026-09-14
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0195_audit_log_global_visible"
down_revision: str | None = "0194_audit_log_tenant_nullable"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_MATCH = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_NO_AMBIENT_TENANT = "NULLIF(current_setting('app.tenant_id', true), '') IS NULL"
_GLOBAL_ROW_VISIBLE = f"{_TENANT_MATCH} OR (tenant_id IS NULL AND {_NO_AMBIENT_TENANT})"


def upgrade() -> None:
    op.execute(
        f"""
        ALTER POLICY "audit_log_tenant_isolation" ON "audit_log"
            USING ({_GLOBAL_ROW_VISIBLE})
            WITH CHECK ({_GLOBAL_ROW_VISIBLE})
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        ALTER POLICY "audit_log_tenant_isolation" ON "audit_log"
            USING ({_TENANT_MATCH})
            WITH CHECK ({_GLOBAL_ROW_VISIBLE})
        """
    )
