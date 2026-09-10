"""Create mailbox_connection with tenant RLS."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0007_mailbox_connection"
down_revision: str | None = "0007_contract"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mailbox_connection",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("grant_id", sa.Text(), nullable=False),
        sa.Column("email_address", sa.Text(), nullable=False),
        sa.Column("folder_id", sa.Text(), nullable=True),
        sa.Column("folder_name", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'connected'"), nullable=False),
        sa.Column("cursor", sa.Text(), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "provider IN ('google', 'microsoft', 'imap')",
            name="ck_mailbox_connection_valid_provider",
        ),
        sa.CheckConstraint(
            "status IN ('connected', 'error', 'revoked')",
            name="ck_mailbox_connection_valid_status",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_mailbox_connection_tenant_id_tenant"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_mailbox_connection"),
        sa.UniqueConstraint(
            "tenant_id",
            "grant_id",
            name="uq_mailbox_connection_tenant_grant",
        ),
    )
    op.create_index("ix_mailbox_connection_tenant_id", "mailbox_connection", ["tenant_id"])
    op.create_index(
        "ix_mailbox_connection_tenant_status",
        "mailbox_connection",
        ["tenant_id", "status"],
    )
    enable_tenant_rls(op, "mailbox_connection")


def downgrade() -> None:
    disable_tenant_rls(op, "mailbox_connection")
    op.drop_table("mailbox_connection")
