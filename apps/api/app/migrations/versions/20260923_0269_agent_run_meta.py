"""Add agent_run.meta for retry accounting (attempt count, no other data).

The provider's retry loop (app/integrations/retry.py) collapses a retried
call into one agent_run row; ``meta.attempts`` is how many real network
attempts that row represents, visible next to the row instead of only in the
external_call audit trail.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0269_agent_run_meta"
down_revision: str | None = "0205_document_chunk_text_sha256"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_run", sa.Column("meta", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_run", "meta")
