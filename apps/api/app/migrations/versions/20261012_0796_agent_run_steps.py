"""Time each step of an AI run and say which check blocked it as a code (#796).

``agent_run.started_at`` places the model call among the run's tool steps,
``agent_action.duration_ms`` is how long a tool step ran, and
``agent_run.block_code`` names the safety check that held a blocked run beside
its free-text ``error``. Existing blocked runs get their code from the words
the activity screen used to match, once, here. No new table, so no RLS change.
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0796_agent_run_steps"
down_revision: str | None = "0785_agreed_from"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CODES = (
    "sender_unverified",
    "document_instruction",
    "firewall",
    "baseline_outlier",
    "model_refused",
)

_BACKFILL = """
UPDATE agent_run SET block_code = CASE
    WHEN error ILIKE 'sender unverified%' THEN 'sender_unverified'
    WHEN error ILIKE '%instruction%' THEN 'document_instruction'
    WHEN error ILIKE 'firewall%' THEN 'firewall'
    WHEN error ILIKE '%against baseline%' THEN 'baseline_outlier'
    WHEN error ILIKE 'model refused%' THEN 'model_refused'
END
WHERE status = 'blocked'
"""


def upgrade() -> None:
    op.add_column("agent_run", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agent_run", sa.Column("block_code", sa.Text(), nullable=True))
    op.create_check_constraint(
        "valid_block_code",
        "agent_run",
        f"block_code IN ({', '.join(repr(code) for code in _CODES)})",
    )
    op.add_column("agent_action", sa.Column("duration_ms", sa.Integer(), nullable=True))
    # A cross-tenant backfill, so it bypasses the statement guard the way every
    # migration data step does (see ``app/migrations/README.md``). Production
    # migrates as the table's owner, apron_migrate, which FORCE ROW LEVEL SECURITY
    # still filters: with no tenant set the UPDATE would match no row. Lifting
    # FORCE for this one statement, inside the migration's transaction, lets the
    # owner see every tenant's runs; it is back before the transaction commits.
    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute("ALTER TABLE agent_run NO FORCE ROW LEVEL SECURITY")
        op.execute(_BACKFILL)
        op.execute("ALTER TABLE agent_run FORCE ROW LEVEL SECURITY")
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous


def downgrade() -> None:
    op.drop_column("agent_action", "duration_ms")
    op.drop_constraint("valid_block_code", "agent_run", type_="check")
    op.drop_column("agent_run", "block_code")
    op.drop_column("agent_run", "started_at")
