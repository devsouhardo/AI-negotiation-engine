"""Mark unverified extracted contract constraints for human review."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0280_contract_review"
down_revision: str | None = "0269_agent_run_meta"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("valid_kind", "contract_constraint", type_="check")
    op.create_check_constraint(
        "valid_kind",
        "contract_constraint",
        "kind IN ('dates', 'pricing', 'min_volume', 'payment_terms', 'renewal', 'termination', "
        "'exclusivity', 'price_adjustment', 'confidentiality')",
    )
    op.add_column(
        "contract_constraint",
        sa.Column(
            "needs_review",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("contract_constraint", "needs_review")
    op.drop_constraint("valid_kind", "contract_constraint", type_="check")
    op.create_check_constraint(
        "valid_kind",
        "contract_constraint",
        "kind IN ('pricing', 'min_volume', 'payment_terms', 'renewal', 'termination', "
        "'exclusivity', 'price_adjustment', 'confidentiality')",
    )
