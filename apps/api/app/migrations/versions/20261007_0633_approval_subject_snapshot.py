"""Snapshot the requested terms on each approval row (#633).

The approvals history read its price from the live negotiation, which a counter
accept overwrites. New rows store the terms at request time; existing rows get
the ask their message recorded (its target claim), or the negotiation's current
target where the message carries none.
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0633_approval_subject_snapshot"
down_revision: str | None = "0639_quote_line_breakdown"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BACKFILL = """
UPDATE approval
SET subject_snapshot = jsonb_build_object(
    'message_id', m.id::text,
    'supplier_id', n.supplier_id::text,
    'canonical_item_id', n.canonical_item_id::text,
    'target_price', COALESCE(
        (
            SELECT (c->>'number')::numeric(18, 6)::text
            FROM jsonb_array_elements(
                CASE WHEN jsonb_typeof(m.claims) = 'array' THEN m.claims ELSE '[]'::jsonb END
            ) AS c
            WHERE c->>'kind' = 'target' AND c->>'number' ~ '^[0-9]+(\\.[0-9]+)?$'
            LIMIT 1
        ),
        n.target_price::text
    ),
    'currency', n.currency
)
FROM negotiation_message m
JOIN negotiation n ON n.id = m.negotiation_id
WHERE approval.subject_type = 'negotiation_message'
  AND approval.subject_id = m.id
  AND approval.subject_snapshot = '{}'::jsonb
"""


def upgrade() -> None:
    op.add_column(
        "approval",
        sa.Column(
            "subject_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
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
    op.drop_column("approval", "subject_snapshot")
