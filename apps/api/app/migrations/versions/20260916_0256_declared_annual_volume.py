"""Add canonical_item.declared_annual_volume, the volume basis of last resort.

``rules.savings.annual_volume`` (#240) falls back to this nullable column
when trailing-12-month invoice and PO quantities are both empty.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0256_declared_annual_volume"
down_revision: str | None = "0255_approval_risk_assessment"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "canonical_item",
        sa.Column("declared_annual_volume", sa.Numeric(18, 6), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("canonical_item", "declared_annual_volume")
