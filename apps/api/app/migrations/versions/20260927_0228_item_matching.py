"""Add canonical item matching vectors, confidence, method, and review payload."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.models.document import EmbeddingVector
from sqlalchemy.dialects import postgresql

revision: str = "0228_item_matching"
down_revision: str | None = "0281_review_item_audience"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # These tables already have enabled and forced tenant RLS policies. ALTER
    # TABLE preserves those policies, so no new policy is required here.
    op.add_column("canonical_item", sa.Column("embedding", EmbeddingVector(1024), nullable=True))
    op.create_index(
        "ix_canonical_item_embedding_hnsw",
        "canonical_item",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.add_column("catalog_item", sa.Column("match_confidence", sa.Numeric(5, 4), nullable=True))
    op.add_column("catalog_item", sa.Column("match_method", sa.Text(), nullable=True))
    op.add_column("review_item", sa.Column("payload", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("review_item", "payload")
    op.drop_column("catalog_item", "match_method")
    op.drop_column("catalog_item", "match_confidence")
    op.drop_index("ix_canonical_item_embedding_hnsw", table_name="canonical_item")
    op.drop_column("canonical_item", "embedding")
