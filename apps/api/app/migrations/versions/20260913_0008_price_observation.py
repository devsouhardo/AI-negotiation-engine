"""Create append-only price observations with tenant RLS."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0008_price_observation"
down_revision: str | None = "0007_mailbox_connection"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "price_observation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("canonical_item_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("quoted_price", sa.Numeric(18, 6), nullable=False),
        sa.Column("quoted_unit", sa.Text(), nullable=False),
        sa.Column("item_pack_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("tax_included", sa.Boolean(), nullable=True),
        sa.Column("tax_rate", sa.Numeric(7, 4), nullable=True),
        sa.Column("freight_amount", sa.Numeric(18, 6), nullable=True),
        sa.Column("incoterm", sa.Text(), nullable=True),
        sa.Column("payment_terms", sa.Text(), nullable=True),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("normalized_unit_price", sa.Numeric(18, 6), nullable=True),
        sa.Column(
            "normalization_status",
            sa.Text(),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "normalization_detail",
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
            "source_type IN ('invoice', 'po', 'quote', 'catalog', 'csv')",
            name="ck_price_observation_valid_source_type",
        ),
        sa.CheckConstraint(
            "quoted_price >= 0",
            name="ck_price_observation_quoted_price_nonnegative",
        ),
        sa.CheckConstraint(
            "quantity IS NULL OR quantity > 0",
            name="ck_price_observation_quantity_positive",
        ),
        sa.CheckConstraint(
            "currency = upper(currency)",
            name="ck_price_observation_currency_upper",
        ),
        sa.CheckConstraint(
            "tax_rate IS NULL OR (tax_rate >= 0 AND tax_rate <= 1)",
            name="ck_price_observation_tax_rate_fraction",
        ),
        sa.CheckConstraint(
            "incoterm IS NULL OR incoterm IN "
            "('EXW','FCA','CPT','CIP','DAP','DPU','DDP','FAS','FOB','CFR','CIF')",
            name="ck_price_observation_valid_incoterm",
        ),
        sa.CheckConstraint(
            "normalization_status IN ('pending', 'normalized', 'unresolved')",
            name="ck_price_observation_valid_normalization_status",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_price_observation_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["canonical_item_id"],
            ["canonical_item.id"],
            name="fk_price_observation_canonical_item_id_canonical_item",
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"], name="fk_price_observation_supplier_id_supplier"
        ),
        sa.ForeignKeyConstraint(
            ["item_pack_id"], ["item_pack.id"], name="fk_price_observation_item_pack_id_item_pack"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_price_observation"),
        sa.UniqueConstraint(
            "tenant_id", "source_type", "source_id", name="uq_price_observation_source"
        ),
    )
    op.create_index("ix_price_observation_tenant_id", "price_observation", ["tenant_id"])
    op.create_index(
        "ix_price_observation_tenant_canonical_item_observed_at",
        "price_observation",
        ["tenant_id", "canonical_item_id", sa.text("observed_at DESC")],
    )
    op.create_index(
        "ix_price_observation_tenant_supplier_observed_at",
        "price_observation",
        ["tenant_id", "supplier_id", sa.text("observed_at DESC")],
    )
    op.create_index(
        "ix_price_observation_tenant_normalization_status_pending",
        "price_observation",
        ["tenant_id", "normalization_status"],
        postgresql_where=sa.text("normalization_status = 'pending'"),
    )
    enable_tenant_rls(op, "price_observation")

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'app') THEN
                EXECUTE 'REVOKE DELETE ON price_observation FROM app';
            END IF;
        END
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION price_observation_immutable_guard()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF ROW(
                OLD.id,
                OLD.tenant_id,
                OLD.canonical_item_id,
                OLD.supplier_id,
                OLD.source_type,
                OLD.source_id,
                OLD.observed_at,
                OLD.quoted_price,
                OLD.quoted_unit,
                OLD.item_pack_id,
                OLD.quantity,
                OLD.currency,
                OLD.tax_included,
                OLD.tax_rate,
                OLD.freight_amount,
                OLD.incoterm,
                OLD.payment_terms,
                OLD.site_id,
                OLD.created_at
            ) IS DISTINCT FROM ROW(
                NEW.id,
                NEW.tenant_id,
                NEW.canonical_item_id,
                NEW.supplier_id,
                NEW.source_type,
                NEW.source_id,
                NEW.observed_at,
                NEW.quoted_price,
                NEW.quoted_unit,
                NEW.item_pack_id,
                NEW.quantity,
                NEW.currency,
                NEW.tax_included,
                NEW.tax_rate,
                NEW.freight_amount,
                NEW.incoterm,
                NEW.payment_terms,
                NEW.site_id,
                NEW.created_at
            ) THEN
                RAISE EXCEPTION 'price_observation is append-only';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER price_observation_immutable
        BEFORE UPDATE ON price_observation
        FOR EACH ROW EXECUTE FUNCTION price_observation_immutable_guard()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS price_observation_immutable ON price_observation")
    op.execute("DROP FUNCTION IF EXISTS price_observation_immutable_guard()")
    disable_tenant_rls(op, "price_observation")
    op.drop_index(
        "ix_price_observation_tenant_normalization_status_pending",
        table_name="price_observation",
    )
    op.drop_index(
        "ix_price_observation_tenant_supplier_observed_at", table_name="price_observation"
    )
    op.drop_index(
        "ix_price_observation_tenant_canonical_item_observed_at", table_name="price_observation"
    )
    op.drop_index("ix_price_observation_tenant_id", table_name="price_observation")
    op.drop_table("price_observation")
