"""Add the ``cancelled`` approval status and cancel pending rows on closed negotiations (#647).

Closing a negotiation now cancels its pending approvals. Rows left pending on a
negotiation closed before that get the same result here.
"""

import os
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0647_cancel_approvals_on_close"
down_revision: str | None = "0610_savings_evidence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CANCEL_ON_CLOSED = """
UPDATE approval
SET status = 'cancelled', decided_at = now(), updated_at = now()
FROM negotiation_message m
JOIN negotiation n ON n.id = m.negotiation_id
WHERE approval.status = 'pending'
  AND approval.subject_type = 'negotiation_message'
  AND approval.subject_id = m.id
  AND n.state = 'CLOSED'
"""


def _unscoped(sql: str) -> None:
    # A cross-tenant data step, so it bypasses the statement guard the way every
    # migration data step does (see ``app/migrations/README.md``).
    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute(sql)
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous


def upgrade() -> None:
    op.drop_constraint("valid_status", "approval", type_="check")
    op.create_check_constraint(
        "valid_status",
        "approval",
        "status IN ('pending', 'approved', 'rejected', 'auto', 'cancelled')",
    )
    _unscoped(_CANCEL_ON_CLOSED)


def downgrade() -> None:
    _unscoped(
        "UPDATE approval SET status = 'pending', decided_at = NULL WHERE status = 'cancelled'"
    )
    op.drop_constraint("valid_status", "approval", type_="check")
    op.create_check_constraint(
        "valid_status", "approval", "status IN ('pending', 'approved', 'rejected', 'auto')"
    )
