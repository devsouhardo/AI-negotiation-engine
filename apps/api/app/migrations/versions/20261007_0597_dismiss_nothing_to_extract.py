"""Dismiss the review items opened for documents with nothing to extract (issue #597).

The extract stage used to route every kind without an extractor (CSV and XLSX
imports, POs) to review as ``extractor_not_implemented``, which is no decision
for a human. It now finishes the stage instead; the items it already opened are
dismissed and their documents return to ``classified``.
"""

import os
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0597_dismiss_nothing_to_extract"
down_revision: str | None = "0622_unresolve_non_positive"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DISMISS = """
WITH dismissed AS (
    UPDATE review_item
    SET status = 'dismissed',
        resolved_at = now(),
        resolution = '{"action": "system_dismiss", "reason": "nothing_to_extract"}'::jsonb
    WHERE status = 'open'
      AND subject_type = 'document'
      AND reason = 'extractor_not_implemented'
    RETURNING subject_id
)
UPDATE document
SET status = 'classified'
WHERE status = 'review' AND id IN (SELECT subject_id FROM dismissed)
"""


def upgrade() -> None:
    # A cross-tenant backfill, so it bypasses the statement guard the way every
    # migration data step does (see ``app/migrations/README.md``).
    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute(_DISMISS)
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous


def downgrade() -> None:
    # Reopening false work items would be wrong; nothing to undo.
    pass
