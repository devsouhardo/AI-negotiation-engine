"""Add a partial unique index on document(tenant_id, message_id).

Backs the inbound-email idempotency key from #217: two inbound messages with
the same Message-ID for the same tenant must collide on this index rather
than create a second document. Rows with no Message-ID (message_id IS NULL)
are excluded so non-email documents are never compared on this column.

Revision ID: 0217_document_message_id_unique
Revises: 0202_negotiation_policy
Create Date: 2026-09-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0217_document_message_id_unique"
down_revision: str | None = "0202_negotiation_policy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "document_tenant_message_id_key",
        "document",
        ["tenant_id", "message_id"],
        unique=True,
        postgresql_where=sa.text("message_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("document_tenant_message_id_key", table_name="document")
