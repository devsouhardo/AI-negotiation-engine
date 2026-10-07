"""Give each negotiation the risk tier of its latest submitted ask (#634).

Submit now writes the computed tier to the negotiation. Negotiations submitted
before that kept a null tier and showed as unscored; they take the tier of
their most recent approval.
"""

import os
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0634_negotiation_risk_tier"
down_revision: str | None = "0660_auth_member_read_grant"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BACKFILL = """
UPDATE negotiation
SET risk_tier = latest.risk_tier
FROM (
    SELECT DISTINCT ON (m.negotiation_id) m.negotiation_id, a.risk_tier
    FROM approval a
    JOIN negotiation_message m ON m.id = a.subject_id
    WHERE a.subject_type = 'negotiation_message'
    ORDER BY m.negotiation_id, a.created_at DESC, a.id DESC
) AS latest
WHERE negotiation.id = latest.negotiation_id AND negotiation.risk_tier IS NULL
"""


def upgrade() -> None:
    # A cross-tenant backfill, so it bypasses the statement guard the way every
    # migration data step does (see ``app/migrations/README.md``).
    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute(_BACKFILL)
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous


def downgrade() -> None:
    # The backfilled tiers are the ones the approvals recorded; nothing to undo.
    pass
