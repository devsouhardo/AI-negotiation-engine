"""Create user_settings (digest opt-out per member) and digest_send, both with tenant RLS."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0268_digest"
down_revision: str | None = "0260_platform_flag"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("user_settings", "digest_send")


def _grant(verb: str, preposition: str) -> None:
    # apron_app needs an explicit grant on every table created after 0189,
    # same as 0266 -- see signals/rls-role-bypasses-rls.md.
    for table in _TABLES:
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                    {verb} SELECT, INSERT, UPDATE, DELETE ON {table} {preposition} apron_app;
                END IF;
            END
            $$;
            """
        )


def upgrade() -> None:
    op.create_table(
        "user_settings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("digest_opt_out", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_user_settings_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name="fk_user_settings_user_id_app_user"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_settings"),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_user_settings_member"),
    )
    op.create_index("ix_user_settings_tenant_id", "user_settings", ["tenant_id"])
    enable_tenant_rls(op, "user_settings")

    op.create_table(
        "digest_send",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("week", sa.Text(), nullable=False),
        sa.Column("message_id", sa.Text(), nullable=False),
        sa.Column(
            "sent_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_digest_send_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name="fk_digest_send_user_id_app_user"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_digest_send"),
        sa.UniqueConstraint("tenant_id", "user_id", "week", name="uq_digest_send_week"),
    )
    op.create_index("ix_digest_send_tenant_id", "digest_send", ["tenant_id"])
    enable_tenant_rls(op, "digest_send")
    _grant("GRANT", "TO")


def downgrade() -> None:
    _grant("REVOKE", "FROM")
    for table in reversed(_TABLES):
        disable_tenant_rls(op, table)
        op.drop_index(f"ix_{table}_tenant_id", table_name=table)
        op.drop_table(table)
