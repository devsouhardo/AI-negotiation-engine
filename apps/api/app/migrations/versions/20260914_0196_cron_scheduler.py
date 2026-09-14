"""Add the global recurring-job registry and tenant timezone setting.

The cron registry is global by design: it is owned by the worker and has no
``tenant_id`` column, so it does not require an RLS policy.

``cron`` is the first table created since #189's ``ALTER DEFAULT PRIVILEGES
FOR ROLE apron_migrate`` landed. That rule only fires for tables created by a
connection literally authenticated as ``apron_migrate``; local dev's
``DATABASE_URL_MIGRATE`` authenticates as the plain ``apron`` superuser
instead (``apron_migrate`` has no local ``LOGIN``), so the default ACL never
attaches and ``apron_app`` gets no privileges on this table. Grant explicitly
here rather than relying on the default ACL, so the table works regardless of
which role's connection created it.

Revision ID: 0196_cron_scheduler
Revises: 0195_audit_log_global_visible
Create Date: 2026-09-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0196_cron_scheduler"
down_revision: str | None = "0195_audit_log_global_visible"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenant_settings",
        sa.Column("timezone", sa.Text(), server_default=sa.text("'UTC'"), nullable=False),
    )
    op.create_table(
        "cron",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("schedule", sa.Text(), nullable=False),
        sa.Column("tenant_fanout", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("last_slot", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("name", name="pk_cron"),
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON cron TO apron_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.drop_table("cron")
    op.drop_column("tenant_settings", "timezone")
