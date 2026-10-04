"""Add job.priority and a claim-order index (issue #567).

The worker claimed strictly ``ORDER BY run_at, id``, so a buyer's tabular import
queued behind the whole document pipeline backlog. Claim order is now
``priority DESC, run_at, id``. ``job`` stays RLS-exempt (``app/db/rls_exempt.txt``).

The partial index covers only claimable rows (queued, or running and possibly
stale), in claim order, so the claim walks it and stops at the first unlocked
due row instead of sorting every queued job. ``ix_job_status_run_at`` stays: the
metrics and jobs-list queries filter by status and order by ``run_at``.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0567_job_priority"
down_revision: str | None = "0558_catalog_item_lower_desc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "job",
        sa.Column("priority", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
    )
    op.create_index(
        "ix_job_claim",
        "job",
        [sa.text("priority DESC"), "run_at", "id"],
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )


def downgrade() -> None:
    op.drop_index("ix_job_claim", table_name="job")
    op.drop_column("job", "priority")
