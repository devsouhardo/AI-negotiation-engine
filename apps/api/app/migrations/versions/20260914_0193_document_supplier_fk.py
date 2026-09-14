"""Add the missing document.supplier_id -> supplier.id foreign key.

The supplier table has existed since #178 merged; ``document.supplier_id`` was
left as a bare, unconstrained column.

Revision ID: 0193_document_supplier_fk
Revises: 0192_constraint_renames
Create Date: 2026-09-14
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0193_document_supplier_fk"
down_revision: str | None = "0192_constraint_renames"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_foreign_key(
        "fk_document_supplier_id_supplier",
        "document",
        "supplier",
        ["supplier_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_document_supplier_id_supplier", "document", type_="foreignkey")
