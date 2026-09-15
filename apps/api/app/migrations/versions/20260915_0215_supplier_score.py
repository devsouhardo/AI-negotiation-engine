"""Add tenant score weights and append-only supplier score history.

Revision ID: 0215_supplier_score
Revises: 0235_evidence
Create Date: 2026-09-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0215_supplier_score"
down_revision: str | None = "0235_evidence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenant_settings",
        sa.Column(
            "score_weights",
            postgresql.JSONB(),
            server_default=sa.text(
                '\'{"price": 40, "accuracy": 25, "responsiveness": 20, "compliance": 15}\'::jsonb'
            ),
            nullable=False,
        ),
    )
    op.create_table(
        "supplier_score_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column(
            "scored_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("score", sa.Numeric(5, 2), nullable=True),
        sa.Column("components", postgresql.JSONB(), nullable=False),
        sa.CheckConstraint(
            "score IS NULL OR score BETWEEN 0 AND 100",
            name="ck_supplier_score_history_valid_score",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_supplier_score_history_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"],
            ["supplier.id"],
            name="fk_supplier_score_history_supplier_id_supplier",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_supplier_score_history"),
    )
    op.create_index(
        "ix_supplier_score_history_tenant_supplier_scored_at",
        "supplier_score_history",
        ["tenant_id", "supplier_id", "scored_at"],
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON supplier_score_history TO apron_app;
            END IF;
        END
        $$;
        """
    )
    enable_tenant_rls(op, "supplier_score_history")


def downgrade() -> None:
    disable_tenant_rls(op, "supplier_score_history")
    op.drop_index(
        "ix_supplier_score_history_tenant_supplier_scored_at",
        table_name="supplier_score_history",
    )
    op.drop_table("supplier_score_history")
    op.drop_column("tenant_settings", "score_weights")
