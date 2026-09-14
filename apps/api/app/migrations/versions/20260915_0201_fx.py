"""Create global ECB rates and tenant FX overrides.

The ECB reference table intentionally has no ``tenant_id`` column: its rows are
public reference data shared by every tenant.  Manual overrides are tenant
data, so their RLS policy is installed in this same revision as the table.

Revision ID: 0201_fx
Revises: 0200_import_tables_app_grants
Create Date: 2026-09-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0201_fx"
down_revision: str | None = "0200_import_tables_app_grants"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fx_rate",
        sa.Column("rate_date", sa.Date(), nullable=False),
        sa.Column("quote", sa.CHAR(length=3), nullable=False),
        sa.Column("rate", sa.Numeric(18, 8), nullable=False),
        sa.CheckConstraint("quote = upper(quote)", name="ck_fx_rate_valid_quote_currency"),
        sa.CheckConstraint("rate > 0", name="ck_fx_rate_positive_rate"),
        sa.PrimaryKeyConstraint("rate_date", "quote", name="pk_fx_rate"),
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON fx_rate TO apron_app;
            END IF;
        END
        $$;
        """
    )

    op.create_table(
        "fx_override",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("currency", sa.CHAR(length=3), nullable=False),
        sa.Column("rate_to_base", sa.Numeric(18, 8), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("currency = upper(currency)", name="ck_fx_override_valid_currency"),
        sa.CheckConstraint("rate_to_base > 0", name="ck_fx_override_positive_rate_to_base"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_fx_override_tenant_id"),
        sa.PrimaryKeyConstraint("id", name="pk_fx_override"),
        sa.UniqueConstraint(
            "tenant_id",
            "currency",
            "valid_from",
            name="uq_fx_override_tenant_currency_date",
        ),
    )
    op.create_index("ix_fx_override_tenant_id", "fx_override", ["tenant_id"])
    op.create_index(
        "ix_fx_override_tenant_currency_valid_from",
        "fx_override",
        ["tenant_id", "currency", "valid_from"],
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON fx_override TO apron_app;
            END IF;
        END
        $$;
        """
    )
    enable_tenant_rls(op, "fx_override")


def downgrade() -> None:
    disable_tenant_rls(op, "fx_override")
    op.drop_index("ix_fx_override_tenant_currency_valid_from", table_name="fx_override")
    op.drop_index("ix_fx_override_tenant_id", table_name="fx_override")
    op.drop_table("fx_override")
    op.drop_table("fx_rate")
