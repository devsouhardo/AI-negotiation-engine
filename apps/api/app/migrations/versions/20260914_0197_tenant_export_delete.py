"""Add tenant export tracking and the global deletion log."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0197_tenant_export_delete"
down_revision: str | None = "0196_cron_scheduler"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tenant_export",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), server_default="queued", nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=True),
        sa.Column("manifest_sha256", sa.Text(), nullable=True),
        sa.Column("row_counts", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="valid_status",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_tenant_export_tenant_id"),
        sa.PrimaryKeyConstraint("id", name="pk_tenant_export"),
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON tenant_export TO apron_app;
            END IF;
        END
        $$;
        """
    )
    op.create_index("ix_tenant_export_tenant_id", "tenant_export", ["tenant_id"])
    enable_tenant_rls(op, "tenant_export")

    op.create_table(
        "tenant_deletion_log",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_slug", sa.Text(), nullable=False),
        sa.Column("row_counts", postgresql.JSONB(), nullable=False),
        sa.Column("object_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_tenant_deletion_log"),
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON tenant_deletion_log TO apron_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.drop_table("tenant_deletion_log")
    disable_tenant_rls(op, "tenant_export")
    op.drop_index("ix_tenant_export_tenant_id", table_name="tenant_export")
    op.drop_table("tenant_export")
