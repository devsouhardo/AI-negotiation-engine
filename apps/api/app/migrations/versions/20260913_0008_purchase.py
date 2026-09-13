"""Create purchase requests and purchase orders with tenant RLS."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0008_purchase"
down_revision: str | None = "0008_price_observation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "purchase_request",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("requester_user_id", sa.Uuid(), nullable=False),
        sa.Column("needed_by", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'draft'"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'open', 'rfq_sent', 'closed', 'cancelled')",
            name="valid_status",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_purchase_request_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["requester_user_id"],
            ["app_user.id"],
            name="fk_purchase_request_requester_user_id_app_user",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_purchase_request"),
    )
    op.create_index("ix_purchase_request_tenant_id", "purchase_request", ["tenant_id"])
    op.create_index(
        "ix_purchase_request_tenant_status",
        "purchase_request",
        ["tenant_id", "status"],
    )
    enable_tenant_rls(op, "purchase_request")

    op.create_table(
        "purchase_request_line",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("purchase_request_id", sa.Uuid(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("canonical_item_id", sa.Uuid(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_purchase_request_line_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["purchase_request_id"],
            ["purchase_request.id"],
            name="fk_purchase_request_line_purchase_request_id_purchase_request",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_item_id"],
            ["canonical_item.id"],
            name="fk_purchase_request_line_canonical_item_id_canonical_item",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_purchase_request_line"),
        sa.UniqueConstraint(
            "purchase_request_id",
            "line_no",
            name="uq_purchase_request_line_request_line_no",
        ),
    )
    op.create_index("ix_purchase_request_line_tenant_id", "purchase_request_line", ["tenant_id"])
    enable_tenant_rls(op, "purchase_request_line")

    op.create_table(
        "purchase_order",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("po_number", sa.Text(), nullable=False),
        sa.Column("ordered_at", sa.Date(), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("source_hash", sa.CHAR(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_purchase_order_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"], name="fk_purchase_order_supplier_id_supplier"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_purchase_order"),
        sa.UniqueConstraint("tenant_id", "po_number", name="uq_purchase_order_tenant_number"),
    )
    op.create_index("ix_purchase_order_tenant_id", "purchase_order", ["tenant_id"])
    op.create_index(
        "ix_purchase_order_tenant_supplier_ordered_at",
        "purchase_order",
        ["tenant_id", "supplier_id", sa.text("ordered_at DESC")],
    )
    enable_tenant_rls(op, "purchase_order")

    op.create_table(
        "purchase_order_line",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("catalog_item_id", sa.Uuid(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("unit_price", sa.Numeric(18, 6), nullable=False),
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
            "tax_rate IS NULL OR (tax_rate >= 0 AND tax_rate <= 1)",
            name="tax_rate_valid",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_purchase_order_line_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["purchase_order_id"],
            ["purchase_order.id"],
            name="fk_purchase_order_line_purchase_order_id_purchase_order",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["catalog_item_id"],
            ["catalog_item.id"],
            name="fk_purchase_order_line_catalog_item_id_catalog_item",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_purchase_order_line"),
        sa.UniqueConstraint(
            "purchase_order_id",
            "line_no",
            name="uq_purchase_order_line_order_line_no",
        ),
    )
    op.create_index("ix_purchase_order_line_tenant_id", "purchase_order_line", ["tenant_id"])
    enable_tenant_rls(op, "purchase_order_line")


def downgrade() -> None:
    disable_tenant_rls(op, "purchase_order_line")
    op.drop_index("ix_purchase_order_line_tenant_id", table_name="purchase_order_line")
    op.drop_table("purchase_order_line")

    disable_tenant_rls(op, "purchase_order")
    op.drop_index("ix_purchase_order_tenant_supplier_ordered_at", table_name="purchase_order")
    op.drop_index("ix_purchase_order_tenant_id", table_name="purchase_order")
    op.drop_table("purchase_order")

    disable_tenant_rls(op, "purchase_request_line")
    op.drop_index("ix_purchase_request_line_tenant_id", table_name="purchase_request_line")
    op.drop_table("purchase_request_line")

    disable_tenant_rls(op, "purchase_request")
    op.drop_index("ix_purchase_request_tenant_status", table_name="purchase_request")
    op.drop_index("ix_purchase_request_tenant_id", table_name="purchase_request")
    op.drop_table("purchase_request")
