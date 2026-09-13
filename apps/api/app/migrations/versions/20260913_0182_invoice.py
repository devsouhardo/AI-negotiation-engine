"""Create invoices and invoice lines with tenant RLS."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0182"
down_revision: str | None = "0008_purchase"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "invoice",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_number", sa.Text(), nullable=False),
        sa.Column("issued_at", sa.Date(), nullable=False),
        sa.Column("paid_at", sa.Date(), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "paid_at IS NULL OR paid_at >= issued_at",
            name="paid_at_after_issued",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_invoice_tenant_id_tenant"),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"], name="fk_invoice_supplier_id_supplier"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_invoice"),
        sa.UniqueConstraint(
            "tenant_id",
            "supplier_id",
            "invoice_number",
            name="uq_invoice_tenant_supplier_number",
        ),
    )
    op.create_index("ix_invoice_tenant_id", "invoice", ["tenant_id"])
    op.create_index(
        "ix_invoice_tenant_supplier_issued_at",
        "invoice",
        ["tenant_id", "supplier_id", sa.text("issued_at DESC")],
    )
    op.create_index(
        "ix_invoice_tenant_issued_at",
        "invoice",
        ["tenant_id", sa.text("issued_at DESC")],
    )
    enable_tenant_rls(op, "invoice")

    op.create_table(
        "invoice_line",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("catalog_item_id", sa.Uuid(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("unit_price", sa.Numeric(18, 6), nullable=False),
        sa.Column("line_type", sa.Text(), server_default=sa.text("'goods'"), nullable=False),
        sa.Column("tax_included", sa.Boolean(), nullable=True),
        sa.Column("tax_rate", sa.Numeric(7, 4), nullable=True),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint(
            "line_type IN ('goods', 'freight', 'discount', 'tax', 'other')",
            name="valid_type",
        ),
        sa.CheckConstraint(
            "(line_type = 'discount' AND unit_price <= 0) "
            "OR (line_type <> 'discount' AND unit_price >= 0)",
            name="sign",
        ),
        sa.CheckConstraint(
            "tax_rate IS NULL OR (tax_rate >= 0 AND tax_rate <= 1)",
            name="tax_rate",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_invoice_line_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoice.id"],
            name="fk_invoice_line_invoice_id_invoice",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["catalog_item_id"],
            ["catalog_item.id"],
            name="fk_invoice_line_catalog_item_id_catalog_item",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_invoice_line"),
        sa.UniqueConstraint(
            "invoice_id",
            "line_no",
            name="uq_invoice_line_invoice_line_no",
        ),
    )
    op.create_index("ix_invoice_line_tenant_id", "invoice_line", ["tenant_id"])
    op.create_index(
        "ix_invoice_line_tenant_catalog_item",
        "invoice_line",
        ["tenant_id", "catalog_item_id"],
    )
    enable_tenant_rls(op, "invoice_line")


def downgrade() -> None:
    disable_tenant_rls(op, "invoice_line")
    op.drop_index("ix_invoice_line_tenant_catalog_item", table_name="invoice_line")
    op.drop_index("ix_invoice_line_tenant_id", table_name="invoice_line")
    op.drop_table("invoice_line")

    disable_tenant_rls(op, "invoice")
    op.drop_index("ix_invoice_tenant_issued_at", table_name="invoice")
    op.drop_index("ix_invoice_tenant_supplier_issued_at", table_name="invoice")
    op.drop_index("ix_invoice_tenant_id", table_name="invoice")
    op.drop_table("invoice")
