"""Create negotiation policy with defaults, MVP contract-changes lock and RLS.

Revision ID: 0202_negotiation_policy
Revises: 0201_fx
Create Date: 2026-09-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0202_negotiation_policy"
down_revision: str | None = "0201_fx"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "negotiation_policy",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "max_concession_pct",
            sa.Numeric(5, 2),
            server_default=sa.text("12"),
            nullable=False,
        ),
        sa.Column(
            "min_supplier_score",
            sa.Integer(),
            server_default=sa.text("60"),
            nullable=False,
        ),
        sa.Column(
            "spend_high_threshold",
            sa.Numeric(18, 6),
            server_default=sa.text("25000"),
            nullable=False,
        ),
        sa.Column(
            "payment_terms_max_days",
            sa.Integer(),
            server_default=sa.text("60"),
            nullable=False,
        ),
        sa.Column(
            "allow_volume_commitments",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "allow_contract_changes",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "auto_send_low_risk",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "medium_requires_approval",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "allow_contract_changes = false",
            name="ck_negotiation_policy_contract_changes_mvp_disabled",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_negotiation_policy_tenant_id_tenant"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_negotiation_policy"),
        sa.UniqueConstraint("tenant_id", name="uq_negotiation_policy_tenant_id"),
    )
    op.create_index("ix_negotiation_policy_tenant_id", "negotiation_policy", ["tenant_id"])
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON negotiation_policy TO apron_app;
            END IF;
        END
        $$;
        """
    )
    enable_tenant_rls(op, "negotiation_policy")


def downgrade() -> None:
    disable_tenant_rls(op, "negotiation_policy")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                REVOKE SELECT, INSERT, UPDATE, DELETE ON negotiation_policy FROM apron_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_index("ix_negotiation_policy_tenant_id", table_name="negotiation_policy")
    op.drop_table("negotiation_policy")
