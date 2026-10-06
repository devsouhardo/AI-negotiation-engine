"""Create import_run and import_row with RLS; relax price_observation's canonical item.

``price_observation.canonical_item_id`` was ``NOT NULL`` (#180), but a CSV row
never has a canonical item at import time -- matching happens later, in #228,
which explicitly refuses to auto-create one. The column becomes nullable so a
CSV-sourced observation can record ``canonical_item_id = NULL`` until #228
links it; the FK, its index, and every other constraint are unchanged.

Revision ID: 0199_import_run
Revises: 0198_import_mapping
Create Date: 2026-09-14
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0199_import_run"
down_revision: str | None = "0198_import_mapping"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("price_observation", "canonical_item_id", nullable=True)

    op.create_table(
        "import_run",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("mapping_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.Text(), server_default="queued", nullable=False),
        sa.Column("rows_total", sa.Integer(), server_default="0", nullable=False),
        sa.Column("inserted", sa.Integer(), server_default="0", nullable=False),
        sa.Column("updated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("skipped", sa.Integer(), server_default="0", nullable=False),
        sa.Column("rejected", sa.Integer(), server_default="0", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed')",
            name="ck_import_run_valid_status",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_import_run_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["document.id"], name="fk_import_run_document_id_document"
        ),
        sa.ForeignKeyConstraint(
            ["mapping_id"],
            ["import_mapping.id"],
            name="fk_import_run_mapping_id_import_mapping",
        ),
        sa.ForeignKeyConstraint(["job_id"], ["job.id"], name="fk_import_run_job_id_job"),
        sa.PrimaryKeyConstraint("id", name="pk_import_run"),
    )
    op.create_index("ix_import_run_tenant_id", "import_run", ["tenant_id"], unique=False)
    op.create_index(
        "ix_import_run_tenant_document_mapping",
        "import_run",
        ["tenant_id", "document_id", "mapping_id"],
        unique=False,
    )
    op.create_index(
        "ix_import_run_tenant_status", "import_run", ["tenant_id", "status"], unique=False
    )
    enable_tenant_rls(op, "import_run")

    op.create_table(
        "import_row",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("import_run_id", sa.Uuid(), nullable=False),
        sa.Column("mapping_id", sa.Uuid(), nullable=False),
        sa.Column("row_index", sa.Integer(), nullable=False),
        sa.Column("row_hash", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("entity_type", sa.Text(), nullable=True),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "outcome IN ('inserted', 'updated', 'skipped', 'rejected')",
            name="ck_import_row_valid_outcome",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_import_row_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["import_run_id"],
            ["import_run.id"],
            name="fk_import_row_import_run_id_import_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["mapping_id"],
            ["import_mapping.id"],
            name="fk_import_row_mapping_id_import_mapping",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_import_row"),
        sa.UniqueConstraint("import_run_id", "row_index", name="uq_import_row_run_row_index"),
    )
    op.create_index("ix_import_row_tenant_id", "import_row", ["tenant_id"], unique=False)
    op.create_index(
        "ix_import_row_tenant_run", "import_row", ["tenant_id", "import_run_id"], unique=False
    )
    op.create_index(
        "uq_import_row_tenant_mapping_hash_active",
        "import_row",
        ["tenant_id", "mapping_id", "row_hash"],
        unique=True,
        postgresql_where=sa.text("outcome <> 'rejected'"),
    )
    enable_tenant_rls(op, "import_row")


def downgrade() -> None:
    disable_tenant_rls(op, "import_row")
    op.drop_index("uq_import_row_tenant_mapping_hash_active", table_name="import_row")
    op.drop_index("ix_import_row_tenant_run", table_name="import_row")
    op.drop_index("ix_import_row_tenant_id", table_name="import_row")
    op.drop_table("import_row")

    disable_tenant_rls(op, "import_run")
    op.drop_index("ix_import_run_tenant_status", table_name="import_run")
    op.drop_index("ix_import_run_tenant_document_mapping", table_name="import_run")
    op.drop_index("ix_import_run_tenant_id", table_name="import_run")
    op.drop_table("import_run")

    # Unmapped import rows cannot exist in the older schema; without this the
    # downgrade fails on the first one (#673). A cross-tenant delete, so it
    # bypasses the statement guard like every migration data step.
    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute("DELETE FROM price_observation WHERE canonical_item_id IS NULL")
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous
    op.alter_column("price_observation", "canonical_item_id", nullable=False)
