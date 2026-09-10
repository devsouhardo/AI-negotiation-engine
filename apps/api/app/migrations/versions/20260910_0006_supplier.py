"""Create suppliers and supplier contacts with tenant RLS."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0006_supplier"
down_revision: str | None = "0185"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "supplier",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("normalized_name", sa.Text(), nullable=False),
        sa.Column("do_not_cite", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("score", sa.Numeric(5, 2), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("score BETWEEN 0 AND 100", name="ck_supplier_valid_score"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_supplier_tenant_id_tenant"),
        sa.PrimaryKeyConstraint("id", name="pk_supplier"),
        sa.UniqueConstraint(
            "tenant_id",
            "normalized_name",
            name="uq_supplier_tenant_normalized_name",
        ),
    )
    op.create_index("ix_supplier_tenant_id", "supplier", ["tenant_id"])
    op.create_index("ix_supplier_tenant_name", "supplier", ["tenant_id", "name"])
    enable_tenant_rls(op, "supplier")

    op.create_table(
        "supplier_contact",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), server_default=sa.text("'manual'"), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "source IN ('manual', 'email', 'csv', 'graph')",
            name="ck_supplier_contact_valid_source",
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"],
            ["supplier.id"],
            name="fk_supplier_contact_supplier_id_supplier",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_supplier_contact"),
        sa.UniqueConstraint(
            "tenant_id",
            "supplier_id",
            "email",
            name="uq_supplier_contact_tenant_supplier_email",
        ),
    )
    op.create_index("ix_supplier_contact_tenant_id", "supplier_contact", ["tenant_id"])
    op.create_index(
        "ix_supplier_contact_tenant_email",
        "supplier_contact",
        ["tenant_id", "email"],
    )
    enable_tenant_rls(op, "supplier_contact")


def downgrade() -> None:
    disable_tenant_rls(op, "supplier_contact")
    disable_tenant_rls(op, "supplier")
    op.drop_table("supplier_contact")
    op.drop_table("supplier")
