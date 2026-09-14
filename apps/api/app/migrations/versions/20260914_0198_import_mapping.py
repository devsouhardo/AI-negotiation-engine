"""Create import_mapping with its template/tax check constraints and RLS.

Revision ID: 0198_import_mapping
Revises: 0197_tenant_export_delete
Create Date: 2026-09-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0198_import_mapping"
down_revision: str | None = "0197_tenant_export_delete"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "import_mapping",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("template", sa.Text(), nullable=False),
        sa.Column(
            "column_map", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("tax_convention", sa.Text(), nullable=False),
        sa.Column("currency_default", sa.CHAR(length=3), nullable=True),
        sa.Column("site_default", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "template IN ('po', 'invoice', 'item_master')",
            name="ck_import_mapping_valid_template",
        ),
        sa.CheckConstraint(
            "tax_convention IN ('exclusive', 'inclusive', 'per_row')",
            name="ck_import_mapping_valid_tax_convention",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_import_mapping_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["site_default"], ["site.id"], name="fk_import_mapping_site_default_site"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_import_mapping"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_import_mapping_tenant_name"),
    )
    op.create_index("ix_import_mapping_tenant_id", "import_mapping", ["tenant_id"], unique=False)
    enable_tenant_rls(op, "import_mapping")


def downgrade() -> None:
    disable_tenant_rls(op, "import_mapping")
    op.drop_index("ix_import_mapping_tenant_id", table_name="import_mapping")
    op.drop_table("import_mapping")
