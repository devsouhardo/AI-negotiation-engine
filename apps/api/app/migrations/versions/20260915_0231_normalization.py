"""Add persisted normalization results to observations and quote lines."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0231_normalization"
down_revision: str | None = "0215_supplier_score"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_NORMALIZATION_STATUS_CHECK = "normalization_status IN ('pending', 'normalized', 'unresolved')"
_CONFIDENCE_CHECK = "confidence IS NULL OR confidence IN ('verified', 'probable', 'unverified')"


def _add_columns(table: str) -> None:
    """Add the shared persisted normalization state to one tenant table."""

    if table == "quote_line":
        op.add_column(
            table,
            sa.Column("normalized_unit_price", sa.Numeric(18, 6), nullable=True),
        )
        op.add_column(
            table,
            sa.Column(
                "normalization_status",
                sa.Text(),
                server_default=sa.text("'pending'"),
                nullable=False,
            ),
        )
        op.add_column(
            table,
            sa.Column(
                "normalization_detail",
                postgresql.JSONB(),
                server_default=sa.text("'{}'::jsonb"),
                nullable=False,
            ),
        )

    op.add_column(
        table,
        sa.Column(
            "assumptions",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        table,
        sa.Column(
            "unresolved_reasons",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(table, sa.Column("confidence", sa.Text(), nullable=True))
    op.add_column(table, sa.Column("normalized_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        table,
        sa.Column("stale", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    if table == "quote_line":
        op.create_check_constraint("normalization_status_valid", table, _NORMALIZATION_STATUS_CHECK)
    op.create_check_constraint("confidence_valid", table, _CONFIDENCE_CHECK)


def upgrade() -> None:
    """Persist deterministic normalization values and their provenance."""

    _add_columns("price_observation")
    _add_columns("quote_line")


def _drop_columns(table: str) -> None:
    """Drop the shared persisted normalization state from one tenant table."""

    op.drop_constraint("confidence_valid", table, type_="check")
    if table == "quote_line":
        op.drop_constraint("normalization_status_valid", table, type_="check")
    op.drop_column(table, "stale")
    op.drop_column(table, "normalized_at")
    op.drop_column(table, "confidence")
    op.drop_column(table, "unresolved_reasons")
    op.drop_column(table, "assumptions")
    if table == "quote_line":
        op.drop_column(table, "normalization_detail")
        op.drop_column(table, "normalization_status")
        op.drop_column(table, "normalized_unit_price")


def downgrade() -> None:
    """Remove the persisted normalization columns."""

    _drop_columns("quote_line")
    _drop_columns("price_observation")
