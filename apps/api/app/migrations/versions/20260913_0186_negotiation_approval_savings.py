"""Create negotiation, approval, and savings ledger tables with tenant RLS."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0186_negotiation_savings"
down_revision: str | None = "0183_rfq_quote"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "negotiation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("canonical_item_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.Text(), server_default=sa.text("'INITIATED'"), nullable=False),
        sa.Column("round", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("target_price", sa.Numeric(18, 6), nullable=True),
        sa.Column("walk_away_price", sa.Numeric(18, 6), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("risk_tier", sa.Text(), nullable=True),
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("closed_outcome", sa.Text(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "state IN ('INITIATED', 'TARGET_SET', 'ASK_DRAFTED', 'WAITING_APPROVAL', "
            "'SENT', 'SUPPLIER_RESPONSE', 'ACCEPT', 'COUNTER', 'REJECT', 'CLOSED')",
            name="valid_state",
        ),
        sa.CheckConstraint(
            "risk_tier IS NULL OR risk_tier IN ('low', 'medium', 'high', 'critical')",
            name="valid_risk_tier",
        ),
        sa.CheckConstraint(
            "closed_outcome IS NULL OR closed_outcome IN ('won', 'lost')",
            name="valid_closed_outcome",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_negotiation_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"], name="fk_negotiation_supplier_id_supplier"
        ),
        sa.ForeignKeyConstraint(
            ["canonical_item_id"],
            ["canonical_item.id"],
            name="fk_negotiation_canonical_item_id_canonical_item",
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["app_user.id"], name="fk_negotiation_owner_user_id_app_user"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_negotiation"),
    )
    op.create_index("ix_negotiation_tenant_id", "negotiation", ["tenant_id"])
    enable_tenant_rls(op, "negotiation")

    op.create_table(
        "negotiation_message",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("negotiation_id", sa.Uuid(), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "claims",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("firewall_result", postgresql.JSONB(), nullable=True),
        sa.Column("message_id", sa.Text(), nullable=True),
        sa.Column("in_reply_to", sa.Text(), nullable=True),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("classification", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("direction IN ('out', 'in')", name="valid_direction"),
        sa.CheckConstraint(
            "status IN ('draft', 'blocked', 'approved', 'sent', 'received')",
            name="valid_status",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_negotiation_message_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["negotiation_id"],
            ["negotiation.id"],
            name="fk_negotiation_message_negotiation_id_negotiation",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["document.id"], name="fk_negotiation_message_document_id_document"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_negotiation_message"),
    )
    op.create_index("ix_negotiation_message_tenant_id", "negotiation_message", ["tenant_id"])
    op.create_index(
        "ix_negotiation_message_negotiation_round_direction",
        "negotiation_message",
        ["negotiation_id", "round", "direction"],
    )
    enable_tenant_rls(op, "negotiation_message")

    op.create_table(
        "approval",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("subject_type", sa.Text(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("risk_tier", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "policy_result",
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
            "subject_type IN ('negotiation_message', 'negotiation', 'purchase_order')",
            name="valid_subject_type",
        ),
        sa.CheckConstraint(
            "risk_tier IN ('low', 'medium', 'high', 'critical')",
            name="valid_risk_tier",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'auto')",
            name="valid_status",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_approval_tenant_id_tenant"),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name="fk_approval_requested_by_app_user"
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["app_user.id"], name="fk_approval_decided_by_app_user"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_approval"),
    )
    op.create_index("ix_approval_tenant_id", "approval", ["tenant_id"])
    op.create_index("ix_approval_tenant_status", "approval", ["tenant_id", "status"])
    enable_tenant_rls(op, "approval")

    op.create_table(
        "savings_event",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("canonical_item_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("negotiation_id", sa.Uuid(), nullable=True),
        sa.Column("baseline_price", sa.Numeric(18, 6), nullable=False),
        sa.Column("baseline_source", sa.Text(), nullable=False),
        sa.Column("baseline_observation_id", sa.Uuid(), nullable=False),
        sa.Column("baseline_date", sa.Date(), nullable=False),
        sa.Column("target_price", sa.Numeric(18, 6), nullable=True),
        sa.Column("agreed_price", sa.Numeric(18, 6), nullable=True),
        sa.Column("realized_price", sa.Numeric(18, 6), nullable=True),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("identified_savings", sa.Numeric(18, 6), nullable=True),
        sa.Column("agreed_savings", sa.Numeric(18, 6), nullable=True),
        sa.Column("realized_savings", sa.Numeric(18, 6), nullable=True),
        sa.Column("identified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("agreed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("realized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "evidence_ids",
            postgresql.ARRAY(sa.Uuid()),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
        sa.Column(
            "invoice_ids",
            postgresql.ARRAY(sa.Uuid()),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
        sa.Column("approval_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'identified'"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('identified', 'asked', 'agreed', 'realized', 'cancelled')",
            name="valid_status",
        ),
        sa.CheckConstraint(
            "realized_price IS NULL OR agreed_price IS NOT NULL",
            name="realized_requires_agreed",
        ),
        sa.CheckConstraint(
            "identified_savings IS NULL OR identified_savings >= 0",
            name="identified_savings_nonnegative",
        ),
        sa.CheckConstraint(
            "agreed_savings IS NULL OR agreed_savings >= 0",
            name="agreed_savings_nonnegative",
        ),
        sa.CheckConstraint(
            "realized_savings IS NULL OR realized_savings >= 0",
            name="realized_savings_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_savings_event_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["canonical_item_id"],
            ["canonical_item.id"],
            name="fk_savings_event_canonical_item_id_canonical_item",
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"], name="fk_savings_event_supplier_id_supplier"
        ),
        sa.ForeignKeyConstraint(
            ["negotiation_id"],
            ["negotiation.id"],
            name="fk_savings_event_negotiation_id_negotiation",
        ),
        sa.ForeignKeyConstraint(
            ["baseline_observation_id"],
            ["price_observation.id"],
            name="fk_savings_event_baseline_observation_id_price_observation",
        ),
        sa.ForeignKeyConstraint(
            ["approval_id"], ["approval.id"], name="fk_savings_event_approval_id_approval"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_savings_event"),
    )
    op.create_index("ix_savings_event_tenant_id", "savings_event", ["tenant_id"])
    enable_tenant_rls(op, "savings_event")


def downgrade() -> None:
    disable_tenant_rls(op, "savings_event")
    op.drop_index("ix_savings_event_tenant_id", table_name="savings_event")
    op.drop_table("savings_event")

    disable_tenant_rls(op, "approval")
    op.drop_index("ix_approval_tenant_status", table_name="approval")
    op.drop_index("ix_approval_tenant_id", table_name="approval")
    op.drop_table("approval")

    disable_tenant_rls(op, "negotiation_message")
    op.drop_index(
        "ix_negotiation_message_negotiation_round_direction", table_name="negotiation_message"
    )
    op.drop_index("ix_negotiation_message_tenant_id", table_name="negotiation_message")
    op.drop_table("negotiation_message")

    disable_tenant_rls(op, "negotiation")
    op.drop_index("ix_negotiation_tenant_id", table_name="negotiation")
    op.drop_table("negotiation")
