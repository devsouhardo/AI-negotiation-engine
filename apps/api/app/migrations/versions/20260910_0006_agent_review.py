"""Create agent activity and human review tables with RLS.

Revision ID: 0006_agent_review
Revises: 0005
Create Date: 2026-09-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0006_agent_review"
down_revision: str | None = "0006_supplier"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_run",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt_name", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("subject_type", sa.Text(), nullable=True),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('extract_quote', 'classify_document', 'draft_ask', 'classify_reply', "
            "'match_item', 'extract_contract')",
            name="ck_agent_run_valid_kind",
        ),
        sa.CheckConstraint(
            "status IN ('ok', 'error', 'blocked')",
            name="ck_agent_run_valid_status",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_agent_run"),
    )
    op.create_index(op.f("ix_agent_run_tenant_id"), "agent_run", ["tenant_id"])
    op.create_index(
        "ix_agent_run_tenant_created",
        "agent_run",
        ["tenant_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_agent_run_tenant_subject",
        "agent_run",
        ["tenant_id", "subject_type", "subject_id"],
    )
    enable_tenant_rls(op, "agent_run")

    op.create_table(
        "agent_action",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("tool", sa.Text(), nullable=False),
        sa.Column("input", postgresql.JSONB(), nullable=False),
        sa.Column("output", postgresql.JSONB(), nullable=True),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["agent_run.id"],
            name="fk_agent_action_run_id_agent_run",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_agent_action"),
    )
    op.create_index(op.f("ix_agent_action_tenant_id"), "agent_action", ["tenant_id"])
    enable_tenant_rls(op, "agent_action")

    op.create_table(
        "review_item",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("subject_type", sa.Text(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'open'"), nullable=False),
        sa.Column("resolution", postgresql.JSONB(), nullable=True),
        sa.Column("resolved_by", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('low_confidence_extraction', 'item_match', 'pack_unresolved', "
            "'tax_unresolved', 'sender_mismatch', 'firewall_blocked', 'fabricated_number', "
            "'retention_blocked', 'contract_renewal', 'contract_expiry', 'assumption', 'other')",
            name="ck_review_item_valid_kind",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'resolved', 'dismissed')",
            name="ck_review_item_valid_status",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by"], ["app_user.id"], name="fk_review_item_resolved_by_app_user"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_review_item"),
        sa.UniqueConstraint("tenant_id", "dedupe_key", name="uq_review_item_tenant_dedupe_key"),
    )
    op.create_index(op.f("ix_review_item_tenant_id"), "review_item", ["tenant_id"])
    op.create_index(
        "ix_review_item_tenant_status_kind",
        "review_item",
        ["tenant_id", "status", "kind"],
    )
    enable_tenant_rls(op, "review_item")


def downgrade() -> None:
    disable_tenant_rls(op, "review_item")
    op.drop_index("ix_review_item_tenant_status_kind", table_name="review_item")
    op.drop_index(op.f("ix_review_item_tenant_id"), table_name="review_item")
    op.drop_table("review_item")

    disable_tenant_rls(op, "agent_action")
    op.drop_index(op.f("ix_agent_action_tenant_id"), table_name="agent_action")
    op.drop_table("agent_action")

    disable_tenant_rls(op, "agent_run")
    op.drop_index("ix_agent_run_tenant_subject", table_name="agent_run")
    op.drop_index("ix_agent_run_tenant_created", table_name="agent_run")
    op.drop_index(op.f("ix_agent_run_tenant_id"), table_name="agent_run")
    op.drop_table("agent_run")
