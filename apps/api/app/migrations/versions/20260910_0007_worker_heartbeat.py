"""Create the global worker heartbeat table.

Revision ID: 0007_worker_heartbeat
Revises: 0006_agent_review
Create Date: 2026-09-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0007_worker_heartbeat"
down_revision: str | None = "0006_agent_review"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # No tenant_id column: worker liveness is not tenant data, so this table
    # carries no row-level-security policy (see scripts/rls_exempt.txt).
    op.create_table(
        "worker_heartbeat",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("worker_id", sa.Text(), nullable=False),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("running_jobs", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_worker_heartbeat"),
        sa.UniqueConstraint("worker_id", name="uq_worker_heartbeat_worker_id"),
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS worker_heartbeat")
