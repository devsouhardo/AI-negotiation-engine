"""Add immutable source-price snapshots to negotiation.

Revision ID: 0252_negotiation_create
Revises: 0258_opportunity
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0252_negotiation_create"
down_revision: str | None = "0258_opportunity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Store the alternative and baseline prices as creation-time snapshots."""

    op.add_column("negotiation", sa.Column("reference_price", sa.Numeric(18, 6), nullable=True))
    op.add_column("negotiation", sa.Column("baseline_price", sa.Numeric(18, 6), nullable=True))


def downgrade() -> None:
    """Remove the source-price snapshots."""

    op.drop_column("negotiation", "baseline_price")
    op.drop_column("negotiation", "reference_price")
