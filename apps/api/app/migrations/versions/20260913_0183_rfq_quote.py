"""Create rfq, rfq_line, supplier_quote and quote_line with tenant RLS."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0183_rfq_quote"
down_revision: str | None = "0182"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INCOTERMS = ("EXW", "FCA", "CPT", "CIP", "DAP", "DPU", "DDP", "FAS", "FOB", "CFR", "CIF")


def upgrade() -> None:
    op.create_table(
        "rfq",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("purchase_request_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'draft'"), nullable=False),
        sa.Column("due_at", sa.Date(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("status IN ('draft', 'sent', 'closed')", name="valid_status"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_rfq_tenant_id_tenant"),
        sa.PrimaryKeyConstraint("id", name="pk_rfq"),
    )
    op.create_index("ix_rfq_tenant_id", "rfq", ["tenant_id"])
    op.create_index("ix_rfq_tenant_status", "rfq", ["tenant_id", "status"])
    enable_tenant_rls(op, "rfq")

    op.create_table(
        "rfq_line",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("rfq_id", sa.Uuid(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("canonical_item_id", sa.Uuid(), nullable=False),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_rfq_line_tenant_id_tenant"),
        sa.ForeignKeyConstraint(
            ["rfq_id"], ["rfq.id"], name="fk_rfq_line_rfq_id_rfq", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["canonical_item_id"],
            ["canonical_item.id"],
            name="fk_rfq_line_canonical_item_id_canonical_item",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_rfq_line"),
        sa.UniqueConstraint("rfq_id", "line_no", name="uq_rfq_line_rfq_line_no"),
    )
    op.create_index("ix_rfq_line_tenant_id", "rfq_line", ["tenant_id"])
    enable_tenant_rls(op, "rfq_line")

    op.create_table(
        "supplier_quote",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("rfq_id", sa.Uuid(), nullable=True),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("quoted_at", sa.Date(), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'received'"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('received', 'extracted', 'review', 'superseded')",
            name="valid_status",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_supplier_quote_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(["rfq_id"], ["rfq.id"], name="fk_supplier_quote_rfq_id_rfq"),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"], name="fk_supplier_quote_supplier_id_supplier"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_supplier_quote"),
    )
    op.create_index("ix_supplier_quote_tenant_id", "supplier_quote", ["tenant_id"])
    op.create_index(
        "uq_supplier_quote_tenant_supplier_reference",
        "supplier_quote",
        ["tenant_id", "supplier_id", "reference"],
        unique=True,
        postgresql_where=sa.text("reference IS NOT NULL"),
    )
    op.create_index("ix_supplier_quote_tenant_rfq", "supplier_quote", ["tenant_id", "rfq_id"])
    enable_tenant_rls(op, "supplier_quote")

    op.create_table(
        "quote_line",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_quote_id", sa.Uuid(), nullable=False),
        sa.Column("rfq_line_id", sa.Uuid(), nullable=True),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("line_type", sa.Text(), server_default=sa.text("'goods'"), nullable=False),
        sa.Column("supplier_description", sa.Text(), nullable=False),
        sa.Column("supplier_sku", sa.Text(), nullable=True),
        sa.Column("catalog_item_id", sa.Uuid(), nullable=True),
        sa.Column("canonical_item_id", sa.Uuid(), nullable=True),
        sa.Column("quoted_price", sa.Numeric(18, 6), nullable=False),
        sa.Column("quoted_unit", sa.Text(), nullable=False),
        sa.Column("pack_name", sa.Text(), nullable=True),
        sa.Column("pack_qty_claimed", sa.Numeric(18, 6), nullable=True),
        sa.Column("item_pack_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=True),
        sa.Column("min_quantity", sa.Numeric(18, 6), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("tax_included", sa.Boolean(), nullable=True),
        sa.Column("tax_rate", sa.Numeric(7, 4), nullable=True),
        sa.Column("freight_amount", sa.Numeric(18, 6), nullable=True),
        sa.Column("discount_amount", sa.Numeric(18, 6), nullable=True),
        sa.Column("discount_pct", sa.Numeric(7, 4), nullable=True),
        sa.Column("incoterm", sa.Text(), nullable=True),
        sa.Column("payment_terms", sa.Text(), nullable=True),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("evidence_document_id", sa.Uuid(), nullable=True),
        sa.Column("evidence_page", sa.Integer(), nullable=True),
        sa.Column("evidence_span", sa.Text(), nullable=True),
        sa.Column("evidence_offsets", postgresql.JSONB(), nullable=True),
        sa.Column("extraction_confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "line_type IN ('goods', 'freight', 'discount', 'tax', 'other')",
            name="valid_line_type",
        ),
        sa.CheckConstraint(
            "tax_rate IS NULL OR (tax_rate >= 0 AND tax_rate <= 1)",
            name="valid_tax_rate",
        ),
        sa.CheckConstraint(
            "incoterm IS NULL OR incoterm IN " + str(_INCOTERMS),
            name="valid_incoterm",
        ),
        sa.CheckConstraint(
            "evidence_page IS NULL OR evidence_page > 0", name="evidence_page_positive"
        ),
        sa.CheckConstraint(
            "extraction_confidence IS NULL OR "
            "(extraction_confidence >= 0 AND extraction_confidence <= 1)",
            name="valid_extraction_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_quote_line_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["supplier_quote_id"],
            ["supplier_quote.id"],
            name="fk_quote_line_supplier_quote_id_supplier_quote",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["rfq_line_id"], ["rfq_line.id"], name="fk_quote_line_rfq_line_id_rfq_line"
        ),
        sa.ForeignKeyConstraint(
            ["catalog_item_id"],
            ["catalog_item.id"],
            name="fk_quote_line_catalog_item_id_catalog_item",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_item_id"],
            ["canonical_item.id"],
            name="fk_quote_line_canonical_item_id_canonical_item",
        ),
        sa.ForeignKeyConstraint(
            ["item_pack_id"], ["item_pack.id"], name="fk_quote_line_item_pack_id_item_pack"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_quote_line"),
        sa.UniqueConstraint(
            "supplier_quote_id", "line_no", name="uq_quote_line_supplier_quote_line_no"
        ),
    )
    op.create_index("ix_quote_line_tenant_id", "quote_line", ["tenant_id"])
    op.create_index(
        "ix_quote_line_tenant_canonical_item", "quote_line", ["tenant_id", "canonical_item_id"]
    )
    op.create_index(
        "ix_quote_line_tenant_supplier_quote", "quote_line", ["tenant_id", "supplier_quote_id"]
    )
    enable_tenant_rls(op, "quote_line")


def downgrade() -> None:
    disable_tenant_rls(op, "quote_line")
    op.drop_index("ix_quote_line_tenant_supplier_quote", table_name="quote_line")
    op.drop_index("ix_quote_line_tenant_canonical_item", table_name="quote_line")
    op.drop_index("ix_quote_line_tenant_id", table_name="quote_line")
    op.drop_table("quote_line")

    disable_tenant_rls(op, "supplier_quote")
    op.drop_index("ix_supplier_quote_tenant_rfq", table_name="supplier_quote")
    op.drop_index("uq_supplier_quote_tenant_supplier_reference", table_name="supplier_quote")
    op.drop_index("ix_supplier_quote_tenant_id", table_name="supplier_quote")
    op.drop_table("supplier_quote")

    disable_tenant_rls(op, "rfq_line")
    op.drop_index("ix_rfq_line_tenant_id", table_name="rfq_line")
    op.drop_table("rfq_line")

    disable_tenant_rls(op, "rfq")
    op.drop_index("ix_rfq_tenant_status", table_name="rfq")
    op.drop_index("ix_rfq_tenant_id", table_name="rfq")
    op.drop_table("rfq")
