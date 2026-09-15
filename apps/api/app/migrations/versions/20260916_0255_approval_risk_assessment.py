"""Add approval.risk_assessment so submit can store the tier and its reasons.

``approval.policy_result`` already exists from #186; the risk engine's
``RiskAssessment`` (tier plus every deterministic trigger) needs a column of
its own so the approvals list can answer "why this tier" without recomputing
it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0255_approval_risk_assessment"
down_revision: str | None = "0202_agent_run_cost_kind"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "approval",
        sa.Column(
            "risk_assessment",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("approval", "risk_assessment")
