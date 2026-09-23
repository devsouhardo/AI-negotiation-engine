"""Store a digest of each document chunk's source text."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0205_document_chunk_text_sha256"
down_revision: str | None = "0268_digest"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "document_chunk",
        sa.Column("text_sha256", sa.Text(), server_default=sa.text("''"), nullable=False),
    )
    op.alter_column("document_chunk", "text_sha256", server_default=None)


def downgrade() -> None:
    op.drop_column("document_chunk", "text_sha256")
