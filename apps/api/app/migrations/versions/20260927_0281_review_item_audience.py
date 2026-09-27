"""Add review_item.audience so contract alerts can route to buyers or admins."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0281_review_item_audience"
down_revision: str | None = "0280_contract_review"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "review_item",
        sa.Column(
            "audience",
            sa.Text(),
            server_default="buyer",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "valid_audience",
        "review_item",
        "audience IN ('buyer', 'admin')",
    )


def downgrade() -> None:
    op.drop_constraint("valid_audience", "review_item", type_="check")
    op.drop_column("review_item", "audience")
