"""Create opportunity with tenant RLS, and link negotiation and savings_event to it.

An opportunity is created only from a verified or probable comparison
(CLAUDE.md golden rule 6): the ``confidence <> 'unverified' OR
identified_savings IS NULL`` check is the database-level half of that
guarantee, backed by a matching Pydantic validator in the API schema.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0258_opportunity"
down_revision: str | None = "0257_document_sender_status"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "opportunity",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("canonical_item_id", sa.Uuid(), nullable=True),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("baseline_observation_id", sa.Uuid(), nullable=True),
        sa.Column("alternative_type", sa.Text(), nullable=False),
        sa.Column("alternative_id", sa.Uuid(), nullable=False),
        sa.Column("confidence", sa.Text(), nullable=False),
        sa.Column("identified_savings", sa.Numeric(18, 6), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("annual_volume", sa.Numeric(18, 6), nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.Column("detector_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("last_scanned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dismiss_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('cheaper_quote', 'contract_breach', 'anomaly', 'consolidation', 'terms')",
            name="ck_opportunity_valid_kind",
        ),
        sa.CheckConstraint(
            "confidence IN ('verified', 'probable', 'unverified')",
            name="ck_opportunity_valid_confidence",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'dismissed', 'negotiating', 'won', 'lost')",
            name="ck_opportunity_valid_status",
        ),
        sa.CheckConstraint(
            "confidence <> 'unverified' OR identified_savings IS NULL",
            name="ck_opportunity_no_savings_unverified",
        ),
        sa.CheckConstraint(
            "identified_savings IS NULL OR identified_savings >= 0",
            name="ck_opportunity_savings_nonnegative",
        ),
        sa.CheckConstraint("currency = upper(currency)", name="ck_opportunity_currency_upper"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_opportunity_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["canonical_item_id"],
            ["canonical_item.id"],
            name="fk_opportunity_canonical_item_id_canonical_item",
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"], name="fk_opportunity_supplier_id_supplier"
        ),
        sa.ForeignKeyConstraint(
            ["baseline_observation_id"],
            ["price_observation.id"],
            name="fk_opportunity_baseline_observation_id_price_observation",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_opportunity"),
        sa.UniqueConstraint("tenant_id", "dedupe_key", name="uq_opportunity_tenant_dedupe_key"),
    )
    op.create_index("ix_opportunity_tenant_id", "opportunity", ["tenant_id"])
    op.create_index(
        "ix_opportunity_tenant_status_kind", "opportunity", ["tenant_id", "status", "kind"]
    )
    op.create_index(
        "ix_opportunity_tenant_canonical_item", "opportunity", ["tenant_id", "canonical_item_id"]
    )
    enable_tenant_rls(op, "opportunity")

    op.add_column("negotiation", sa.Column("opportunity_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_negotiation_opportunity_id_opportunity",
        "negotiation",
        "opportunity",
        ["opportunity_id"],
        ["id"],
    )
    op.add_column("savings_event", sa.Column("opportunity_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_savings_event_opportunity_id_opportunity",
        "savings_event",
        "opportunity",
        ["opportunity_id"],
        ["id"],
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON opportunity TO apron_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                REVOKE SELECT, INSERT, UPDATE, DELETE ON opportunity FROM apron_app;
            END IF;
        END
        $$;
        """
    )

    op.drop_constraint("fk_savings_event_opportunity_id_opportunity", "savings_event")
    op.drop_column("savings_event", "opportunity_id")
    op.drop_constraint("fk_negotiation_opportunity_id_opportunity", "negotiation")
    op.drop_column("negotiation", "opportunity_id")

    disable_tenant_rls(op, "opportunity")
    op.drop_index("ix_opportunity_tenant_canonical_item", table_name="opportunity")
    op.drop_index("ix_opportunity_tenant_status_kind", table_name="opportunity")
    op.drop_index("ix_opportunity_tenant_id", table_name="opportunity")
    op.drop_table("opportunity")
