"""Create canonical items, item packs, and supplier catalog items with RLS."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0007_items"
down_revision: str | None = "0007_worker_heartbeat"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "canonical_item",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("base_unit", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_canonical_item_tenant_id_tenant"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_canonical_item"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_canonical_item_tenant_name"),
    )
    op.create_index("ix_canonical_item_tenant_id", "canonical_item", ["tenant_id"])
    op.create_index(
        "ix_canonical_item_tenant_category",
        "canonical_item",
        ["tenant_id", "category"],
    )
    enable_tenant_rls(op, "canonical_item")

    op.create_table(
        "item_pack",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("canonical_item_id", sa.Uuid(), nullable=False),
        sa.Column("pack_name", sa.Text(), nullable=False),
        sa.Column("units_per_pack", sa.Numeric(18, 6), nullable=True),
        sa.Column("confirmed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("confirmed_by", sa.Uuid(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "units_per_pack IS NULL OR units_per_pack > 0",
            name="ck_item_pack_units_per_pack_positive",
        ),
        sa.CheckConstraint(
            "NOT confirmed OR units_per_pack IS NOT NULL",
            name="ck_item_pack_confirmed_has_units",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_item_pack_tenant_id_tenant"),
        sa.ForeignKeyConstraint(
            ["canonical_item_id"],
            ["canonical_item.id"],
            name="fk_item_pack_canonical_item_id_canonical_item",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by"], ["app_user.id"], name="fk_item_pack_confirmed_by_app_user"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_item_pack"),
        sa.UniqueConstraint(
            "tenant_id",
            "canonical_item_id",
            "pack_name",
            name="uq_item_pack_tenant_canonical_item_pack_name",
        ),
    )
    op.create_index("ix_item_pack_tenant_id", "item_pack", ["tenant_id"])
    enable_tenant_rls(op, "item_pack")

    op.create_table(
        "catalog_item",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_sku", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("canonical_item_id", sa.Uuid(), nullable=True),
        sa.Column("item_pack_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_catalog_item_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"], name="fk_catalog_item_supplier_id_supplier"
        ),
        sa.ForeignKeyConstraint(
            ["canonical_item_id"],
            ["canonical_item.id"],
            name="fk_catalog_item_canonical_item_id_canonical_item",
        ),
        sa.ForeignKeyConstraint(
            ["item_pack_id"], ["item_pack.id"], name="fk_catalog_item_item_pack_id_item_pack"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_catalog_item"),
    )
    op.create_index("ix_catalog_item_tenant_id", "catalog_item", ["tenant_id"])
    op.create_index(
        "ix_catalog_item_tenant_canonical_item",
        "catalog_item",
        ["tenant_id", "canonical_item_id"],
    )
    op.create_index(
        "uq_catalog_item_tenant_supplier_sku",
        "catalog_item",
        ["tenant_id", "supplier_id", "supplier_sku"],
        unique=True,
        postgresql_where=sa.text("supplier_sku IS NOT NULL"),
    )
    enable_tenant_rls(op, "catalog_item")


def downgrade() -> None:
    disable_tenant_rls(op, "catalog_item")
    op.drop_index("uq_catalog_item_tenant_supplier_sku", table_name="catalog_item")
    op.drop_index("ix_catalog_item_tenant_canonical_item", table_name="catalog_item")
    op.drop_index("ix_catalog_item_tenant_id", table_name="catalog_item")
    op.drop_table("catalog_item")

    disable_tenant_rls(op, "item_pack")
    op.drop_index("ix_item_pack_tenant_id", table_name="item_pack")
    op.drop_table("item_pack")

    disable_tenant_rls(op, "canonical_item")
    op.drop_index("ix_canonical_item_tenant_category", table_name="canonical_item")
    op.drop_index("ix_canonical_item_tenant_id", table_name="canonical_item")
    op.drop_table("canonical_item")
