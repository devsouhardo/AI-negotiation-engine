"""Create contracts and structured contract constraints with tenant RLS."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0007_contract"
down_revision: str | None = "0007_items"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "contract",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("effective_at", sa.Date(), nullable=False),
        sa.Column("expires_at", sa.Date(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "expires_at IS NULL OR expires_at > effective_at",
            name="dates",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_contract_tenant_id_tenant"),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"], name="fk_contract_supplier_id_supplier"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_contract"),
    )
    op.create_index("ix_contract_tenant_id", "contract", ["tenant_id"])
    op.create_index(
        "uq_contract_tenant_supplier_reference",
        "contract",
        ["tenant_id", "supplier_id", "reference"],
        unique=True,
        postgresql_where=sa.text("reference IS NOT NULL"),
    )
    op.create_index("ix_contract_tenant_supplier", "contract", ["tenant_id", "supplier_id"])
    op.create_index("ix_contract_tenant_expires", "contract", ["tenant_id", "expires_at"])
    enable_tenant_rls(op, "contract")

    op.create_table(
        "contract_constraint",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("contract_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column(
            "value", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("clause_text", sa.Text(), nullable=False),
        sa.Column("clause_ref", sa.Text(), nullable=True),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("extraction_confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('pricing', 'min_volume', 'payment_terms', 'renewal', 'termination', "
            "'exclusivity', 'price_adjustment', 'confidentiality')",
            name="valid_kind",
        ),
        sa.CheckConstraint("page IS NULL OR page > 0", name="page"),
        sa.CheckConstraint(
            "extraction_confidence IS NULL OR "
            "(extraction_confidence >= 0 AND extraction_confidence <= 1)",
            name="confidence",
        ),
        sa.ForeignKeyConstraint(
            ["contract_id"],
            ["contract.id"],
            name="fk_contract_constraint_contract_id_contract",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_contract_constraint_tenant_id_tenant"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_contract_constraint"),
    )
    op.create_index("ix_contract_constraint_tenant_id", "contract_constraint", ["tenant_id"])
    op.create_index(
        "ix_contract_constraint_tenant_contract_kind",
        "contract_constraint",
        ["tenant_id", "contract_id", "kind"],
    )
    enable_tenant_rls(op, "contract_constraint")


def downgrade() -> None:
    disable_tenant_rls(op, "contract_constraint")
    op.drop_index("ix_contract_constraint_tenant_contract_kind", table_name="contract_constraint")
    op.drop_index("ix_contract_constraint_tenant_id", table_name="contract_constraint")
    op.drop_table("contract_constraint")

    disable_tenant_rls(op, "contract")
    op.drop_index("ix_contract_tenant_expires", table_name="contract")
    op.drop_index("ix_contract_tenant_supplier", table_name="contract")
    op.drop_index("uq_contract_tenant_supplier_reference", table_name="contract")
    op.drop_index("ix_contract_tenant_id", table_name="contract")
    op.drop_table("contract")
