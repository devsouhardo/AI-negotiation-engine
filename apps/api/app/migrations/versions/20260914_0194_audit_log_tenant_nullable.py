"""Let audit_log.tenant_id be NULL for global (non-tenant) audit rows.

Per Phase 0 decision D1, a global job (``tenant_id is None``) needs to be able
to record ``job.failed``/``job.dead`` audit rows. Dropping ``NOT NULL`` on the
column is not enough: ``audit_log``'s ``WITH CHECK`` clause compares
``tenant_id`` against the ambient ``app.tenant_id`` setting with ``=``, and
``NULL = NULL`` is not ``TRUE``, so Postgres would reject the insert. The
policy's ``WITH CHECK`` is widened to also allow a NULL ``tenant_id`` row, but
only when there is no ambient tenant context either -- a bug inside
tenant-scoped code can never write an untraceable "global" row. The ``USING``
clause (read side) is untouched: a NULL-tenant row already stays invisible to
every tenant-scoped read, which is the desired behavior for a global row.

Revision ID: 0194_audit_log_tenant_nullable
Revises: 0193_document_supplier_fk
Create Date: 2026-09-14
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0194_audit_log_tenant_nullable"
down_revision: str | None = "0193_document_supplier_fk"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_MATCH = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_NO_AMBIENT_TENANT = "NULLIF(current_setting('app.tenant_id', true), '') IS NULL"


def upgrade() -> None:
    op.alter_column("audit_log", "tenant_id", nullable=True)
    op.execute(
        f"""
        ALTER POLICY "audit_log_tenant_isolation" ON "audit_log"
            USING ({_TENANT_MATCH})
            WITH CHECK (
                {_TENANT_MATCH}
                OR (tenant_id IS NULL AND {_NO_AMBIENT_TENANT})
            )
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        ALTER POLICY "audit_log_tenant_isolation" ON "audit_log"
            USING ({_TENANT_MATCH})
            WITH CHECK ({_TENANT_MATCH})
        """
    )
    op.alter_column("audit_log", "tenant_id", nullable=False)
