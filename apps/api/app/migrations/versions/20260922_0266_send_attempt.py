"""Create send_attempt with tenant RLS; allow negotiation_message.status = awaiting_manual_send.

The typed send tool (#256) has no transport of its own -- it only hands back
a mailto: draft -- so ``negotiation_message.status`` needs a state between
'approved' and 'sent' for the moment the buyer has the draft but has not yet
confirmed sending it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0266_send_attempt"
down_revision: str | None = "0265_realization_link"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_MESSAGE_STATUSES = "status IN ('draft', 'blocked', 'approved', 'sent', 'received')"
_NEW_MESSAGE_STATUSES = (
    "status IN ('draft', 'blocked', 'approved', 'awaiting_manual_send', 'sent', 'received')"
)


def upgrade() -> None:
    op.drop_constraint("valid_status", "negotiation_message", type_="check")
    op.create_check_constraint("valid_status", "negotiation_message", _NEW_MESSAGE_STATUSES)

    op.create_table(
        "send_attempt",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), server_default=sa.text("'mailto'"), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'drafted'"), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("mode IN ('mailto')", name="valid_mode"),
        sa.CheckConstraint("status IN ('drafted', 'sent', 'failed')", name="valid_status"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_send_attempt_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["negotiation_message.id"],
            name="fk_send_attempt_message_id_negotiation_message",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_send_attempt"),
        sa.UniqueConstraint("idempotency_key", name="uq_send_attempt_idempotency_key"),
    )
    op.create_index("ix_send_attempt_tenant_id", "send_attempt", ["tenant_id"])
    enable_tenant_rls(op, "send_attempt")

    # New tables created after migration 0189 are not covered by
    # apron_migrate's default privileges (those only reach objects that role
    # itself created); apron_app needs an explicit grant in this same
    # revision, same as 0202/0265 -- see signals/rls-role-bypasses-rls.md.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON send_attempt TO apron_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                REVOKE SELECT, INSERT, UPDATE, DELETE ON send_attempt FROM apron_app;
            END IF;
        END
        $$;
        """
    )
    disable_tenant_rls(op, "send_attempt")
    op.drop_index("ix_send_attempt_tenant_id", table_name="send_attempt")
    op.drop_table("send_attempt")

    op.drop_constraint("valid_status", "negotiation_message", type_="check")
    op.create_check_constraint("valid_status", "negotiation_message", _OLD_MESSAGE_STATUSES)
