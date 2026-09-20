"""Add document.sender_status column, constraint, and index (issue #220)."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0257_document_sender_status"
down_revision: str | None = "0257_supplier_contact_capture"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "document",
        sa.Column("sender_status", sa.Text(), nullable=False, server_default="unchecked"),
    )
    op.create_check_constraint(
        "ck_document_valid_sender_status",
        "document",
        "sender_status IN ('unchecked', 'verified', 'unknown', 'mismatch')",
    )
    op.create_index(
        "ix_document_tenant_sender_status",
        "document",
        ["tenant_id", "sender_status"],
    )


def downgrade() -> None:
    op.drop_index("ix_document_tenant_sender_status", table_name="document")
    op.drop_constraint("ck_document_valid_sender_status", "document", type_="check")
    op.drop_column("document", "sender_status")
