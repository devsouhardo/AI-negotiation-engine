"""Track a negotiation's in-flight draft for the draft_ask job (issue #754).

Drafting the next ask moved out of the request into a job: the request records
when the draft was asked for, and the job clears it, leaving a reason in
``draft_error`` when the draft could not be written. Both columns are on
``negotiation``, whose RLS policy already covers them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0754_negotiation_draft_job"
down_revision: str | None = "0581_erase_orphaned_app_users"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "negotiation",
        sa.Column("draft_requested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("negotiation", sa.Column("draft_error", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("negotiation", "draft_error")
    op.drop_column("negotiation", "draft_requested_at")
