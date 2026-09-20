"""Add ``confidence`` to savings_event so probable opportunities can create one too.

RLS already covers ``savings_event`` from #186; this is a column-only change.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0264_savings_event_confidence"
down_revision: str | None = "0252_negotiation_create"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "savings_event",
        sa.Column("confidence", sa.Text(), server_default=sa.text("'verified'"), nullable=False),
    )
    op.create_check_constraint(
        "valid_confidence", "savings_event", "confidence IN ('verified', 'probable')"
    )


def downgrade() -> None:
    op.drop_constraint("valid_confidence", "savings_event", type_="check")
    op.drop_column("savings_event", "confidence")
