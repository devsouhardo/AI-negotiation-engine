"""Add the landed price breakdown to quote_line."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0639_quote_line_breakdown"
down_revision: str | None = "0647_cancel_approvals_on_close"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = ("unit_price_ex_tax", "freight_per_unit", "discount_per_unit")


def upgrade() -> None:
    """Persist the ex-tax price, freight and discount each landed price was built from."""

    for column in _COLUMNS:
        op.add_column("quote_line", sa.Column(column, sa.Numeric(18, 6), nullable=True))


def downgrade() -> None:
    """Remove the persisted breakdown columns."""

    for column in reversed(_COLUMNS):
        op.drop_column("quote_line", column)
