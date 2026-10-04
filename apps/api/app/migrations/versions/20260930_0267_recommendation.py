"""Supplier score v2 default weights and the recommendation table with tenant RLS.

Score v2 (#267) adds ``reliability`` and ``quote_discipline`` components. The
``tenant_settings.score_weights`` default moves to the v2 split, and rows still
holding the untouched v1 default move with it; a tenant that customised its
weights keeps them (the two new components then take their default weight).

``recommendation`` stores the latest deterministic supplier recommendation per
canonical item, refreshed by the opportunity scan job.
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0267_recommendation"
down_revision: str | None = "0282_line_type_meta"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_V1_WEIGHTS = '{"price": 40, "accuracy": 25, "responsiveness": 20, "compliance": 15}'
_V2_WEIGHTS = (
    '{"price": 35, "accuracy": 20, "responsiveness": 15, "compliance": 10, '
    '"reliability": 15, "quote_discipline": 5}'
)


def _swap_weights(*, old: str, new: str) -> None:
    """Move rows still on the ``old`` default to ``new``; customised rows stay.

    A cross-tenant backfill, so it bypasses the statement guard the way every
    migration data step does (see ``app/migrations/README.md``).
    """

    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute(
            sa.text(
                "UPDATE tenant_settings SET score_weights = CAST(:new AS jsonb) "
                "WHERE score_weights = CAST(:old AS jsonb)"
            ).bindparams(old=old, new=new)
        )
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous


def upgrade() -> None:
    op.alter_column(
        "tenant_settings",
        "score_weights",
        server_default=sa.text(f"'{_V2_WEIGHTS}'::jsonb"),
    )
    _swap_weights(old=_V1_WEIGHTS, new=_V2_WEIGHTS)

    op.create_table(
        "recommendation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("canonical_item_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=True),
        sa.Column("result", postgresql.JSONB(), nullable=False),
        sa.Column("inputs_hash", sa.Text(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('recommended', 'insufficient_data', 'blocked')",
            name="ck_recommendation_valid_status",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_recommendation_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["canonical_item_id"],
            ["canonical_item.id"],
            name="fk_recommendation_canonical_item_id_canonical_item",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"],
            ["supplier.id"],
            name="fk_recommendation_supplier_id_supplier",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_recommendation"),
        sa.UniqueConstraint("tenant_id", "canonical_item_id", name="uq_recommendation_tenant_item"),
    )
    op.create_index("ix_recommendation_tenant_id", "recommendation", ["tenant_id"])
    enable_tenant_rls(op, "recommendation")

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON recommendation TO apron_app;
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
                REVOKE SELECT, INSERT, UPDATE, DELETE ON recommendation FROM apron_app;
            END IF;
        END
        $$;
        """
    )
    disable_tenant_rls(op, "recommendation")
    op.drop_index("ix_recommendation_tenant_id", table_name="recommendation")
    op.drop_table("recommendation")

    _swap_weights(old=_V2_WEIGHTS, new=_V1_WEIGHTS)
    op.alter_column(
        "tenant_settings",
        "score_weights",
        server_default=sa.text(f"'{_V1_WEIGHTS}'::jsonb"),
    )
