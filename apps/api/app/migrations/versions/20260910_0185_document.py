"""Create documents, searchable chunks, and their vector indexes."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from app.models.document import EmbeddingVector
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0185"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "document",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=True),
        sa.Column("mime", sa.Text(), nullable=True),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=True),
        # TODO(#178): add the supplier(id) FK once the supplier migration lands.
        sa.Column(
            "kind",
            sa.Text(),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Text(),
            server_default=sa.text("'received'"),
            nullable=False,
        ),
        sa.Column(
            "parent_document_id",
            sa.Uuid(),
            sa.ForeignKey("document.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("message_id", sa.Text(), nullable=True),
        sa.Column("raw_deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "meta",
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
            "source IN ('upload', 'email', 'graph', 'gmail', 'csv')",
            name="ck_document_valid_source",
        ),
        sa.CheckConstraint(
            "kind IN ('quote', 'invoice', 'contract', 'po', 'email', 'other', 'unknown')",
            name="ck_document_valid_kind",
        ),
        sa.CheckConstraint(
            "status IN ("
            "'received', 'parsed', 'classified', 'extracted', 'review', "
            "'quarantined', 'failed'"
            ")",
            name="ck_document_valid_status",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_document_tenant_id_tenant"),
        sa.PrimaryKeyConstraint("id", name="pk_document"),
        sa.UniqueConstraint("tenant_id", "sha256", name="uq_document_tenant_sha256"),
    )
    op.create_index("ix_document_tenant_id", "document", ["tenant_id"])
    op.create_index("ix_document_tenant_status", "document", ["tenant_id", "status"])
    op.create_index("ix_document_tenant_kind", "document", ["tenant_id", "kind"])
    op.create_index("ix_document_tenant_supplier", "document", ["tenant_id", "supplier_id"])

    op.create_table(
        "document_chunk",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("document.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", EmbeddingVector(1024), nullable=True),
        sa.Column(
            "tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('simple', text)", persisted=True),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_document_chunk_tenant_id_tenant"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_chunk"),
        sa.UniqueConstraint("document_id", "ordinal", name="uq_document_chunk_document_ordinal"),
    )
    op.create_index("ix_document_chunk_tenant_id", "document_chunk", ["tenant_id"])
    op.create_index(
        "ix_document_chunk_embedding_hnsw",
        "document_chunk",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index(
        "ix_document_chunk_tsv_gin",
        "document_chunk",
        ["tsv"],
        postgresql_using="gin",
    )

    enable_tenant_rls(op, "document")
    enable_tenant_rls(op, "document_chunk")


def downgrade() -> None:
    disable_tenant_rls(op, "document_chunk")
    disable_tenant_rls(op, "document")
    op.drop_table("document_chunk")
    op.drop_table("document")
