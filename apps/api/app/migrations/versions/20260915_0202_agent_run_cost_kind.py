"""Let agent_run accept every prompt and a null cost.

The provider (#202) writes one agent_run per model call with kind =
prompt.name, and cost_usd is null when AI_PRICING_JSON has no entry for the
model. The original table pinned kind to six names and made cost_usd NOT NULL,
so a ping prompt or an unpriced model could not be recorded. Prompt names are
validated by the prompt registry (#203), not by the table.

Revision ID: 0202_agent_run_cost_kind
Revises: 0231_normalization
Create Date: 2026-09-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0202_agent_run_cost_kind"
down_revision: str | None = "0231_normalization"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ORIGINAL_KINDS = (
    "'extract_quote', 'classify_document', 'draft_ask', 'classify_reply', "
    "'match_item', 'extract_contract'"
)


def upgrade() -> None:
    op.alter_column("agent_run", "cost_usd", existing_type=sa.Numeric(12, 6), nullable=True)
    op.drop_constraint("ck_agent_run_valid_kind", "agent_run", type_="check")


def downgrade() -> None:
    op.create_check_constraint(
        "ck_agent_run_valid_kind", "agent_run", f"kind IN ({_ORIGINAL_KINDS})"
    )
    op.alter_column("agent_run", "cost_usd", existing_type=sa.Numeric(12, 6), nullable=False)
