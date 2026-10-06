"""Mark normalized prices at or below zero unresolved (issue #622).

Normalization now refuses a zero or negative goods price, and comparison blocks
one. Rows normalized before that kept a landed price <= 0 that comparison ranked
as the best price, so they get the same result the job now writes.
"""

import os
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0622_unresolve_non_positive"
down_revision: str | None = "0576_erase_price_observations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UNRESOLVE = """
UPDATE {table}
SET normalization_status = 'unresolved',
    normalized_unit_price = NULL,
    assumptions = '[]'::jsonb,
    unresolved_reasons = '["non_positive_price"]'::jsonb,
    confidence = 'unverified',
    stale = false,
    normalized_at = now(),
    normalization_detail = jsonb_build_object(
        'assumptions', '[]'::jsonb,
        'unresolved_reasons', '["non_positive_price"]'::jsonb,
        'confidence', 'unverified',
        'stale', false
    )
WHERE normalization_status = 'normalized' AND normalized_unit_price <= 0
"""


def upgrade() -> None:
    # A cross-tenant backfill, so it bypasses the statement guard the way every
    # migration data step does (see ``app/migrations/README.md``).
    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        for table in ("quote_line", "price_observation"):
            op.execute(_UNRESOLVE.format(table=table))
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous


def downgrade() -> None:
    # The old values were wrong; a renormalize recomputes whatever the rules allow.
    pass
