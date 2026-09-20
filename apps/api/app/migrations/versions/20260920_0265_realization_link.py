"""Create realization_link with tenant RLS: the realization matcher's idempotency table.

One row per (savings_event, price_observation) pair the matcher has already
proven (#265); the unique constraint is the whole "never double count"
guarantee, and ``source_type`` records whether the proof was an invoice or a
purchase order.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0265_realization_link"
down_revision: str | None = "0264_savings_event_confidence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "realization_link",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "source_type IN ('invoice', 'po')",
            name="ck_realization_link_valid_source_type",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_realization_link_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["savings_event.id"],
            name="fk_realization_link_event_id_savings_event",
        ),
        sa.ForeignKeyConstraint(
            ["observation_id"],
            ["price_observation.id"],
            name="fk_realization_link_observation_id_price_observation",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_realization_link"),
        sa.UniqueConstraint(
            "event_id", "observation_id", name="uq_realization_link_event_observation"
        ),
    )
    op.create_index("ix_realization_link_tenant_id", "realization_link", ["tenant_id"])
    op.create_index(
        "ix_realization_link_tenant_event", "realization_link", ["tenant_id", "event_id"]
    )
    enable_tenant_rls(op, "realization_link")

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON realization_link TO apron_app;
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
                REVOKE SELECT, INSERT, UPDATE, DELETE ON realization_link FROM apron_app;
            END IF;
        END
        $$;
        """
    )

    disable_tenant_rls(op, "realization_link")
    op.drop_index("ix_realization_link_tenant_event", table_name="realization_link")
    op.drop_index("ix_realization_link_tenant_id", table_name="realization_link")
    op.drop_table("realization_link")
