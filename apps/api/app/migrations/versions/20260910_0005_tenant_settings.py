"""Create tenant settings with defaults, constraints and RLS.

Revision ID: 0005
Revises: 0004
Create Date: 2026-09-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tenant_settings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "base_currency",
            sa.CHAR(length=3),
            server_default=sa.text("'USD'"),
            nullable=False,
        ),
        sa.Column(
            "region",
            sa.Text(),
            server_default=sa.text("'us'"),
            nullable=False,
        ),
        sa.Column("region_locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retention_days", sa.Integer(), server_default=sa.text("365"), nullable=False),
        sa.Column(
            "tax_default",
            sa.Text(),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
        sa.Column(
            "digest_enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "autonomy_level",
            sa.SmallInteger(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column(
            "won_definition",
            sa.Text(),
            server_default=sa.text(
                "'Supplier-written confirmation; manual agreed price allowed with buyer evidence'"
            ),
            nullable=False,
        ),
        sa.Column(
            "single_site",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "checklist",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "base_currency ~ '^[A-Z]{3}$'", name="ck_tenant_settings_valid_base_currency"
        ),
        sa.CheckConstraint("region IN ('us', 'eu')", name="ck_tenant_settings_valid_region"),
        sa.CheckConstraint("retention_days >= 30", name="ck_tenant_settings_retention_minimum"),
        sa.CheckConstraint(
            "tax_default IN ('exclusive', 'inclusive', 'unknown')",
            name="ck_tenant_settings_valid_tax",
        ),
        sa.CheckConstraint(
            "autonomy_level BETWEEN 0 AND 2", name="ck_tenant_settings_autonomy_mvp_range"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_tenant_settings_tenant_id_tenant"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_tenant_settings"),
        sa.UniqueConstraint("tenant_id", name="uq_tenant_settings_tenant_id"),
    )
    enable_tenant_rls(op, "tenant_settings")


def downgrade() -> None:
    disable_tenant_rls(op, "tenant_settings")
    op.drop_table("tenant_settings")
