"""Add fx_rate and fx_rate_date to quote_line."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0514_quote_line_fx"
down_revision: str | None = "0232_rfq_draft"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Persist the FX rate and rate date used to normalize each quote line."""

    op.add_column("quote_line", sa.Column("fx_rate", sa.Numeric(18, 8), nullable=True))
    op.add_column("quote_line", sa.Column("fx_rate_date", sa.Date(), nullable=True))


def downgrade() -> None:
    """Remove the persisted FX rate columns."""

    op.drop_column("quote_line", "fx_rate_date")
    op.drop_column("quote_line", "fx_rate")
