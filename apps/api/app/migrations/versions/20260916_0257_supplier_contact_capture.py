"""Supplier contact capture: seen_count column and inbound source constraint.

Epic #137, Issue #212.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0257_supplier_contact_capture"
down_revision: str | None = "0256_declared_annual_volume"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "supplier_contact",
        sa.Column("seen_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.drop_constraint("ck_supplier_contact_valid_source", "supplier_contact", type_="check")
    op.create_check_constraint(
        "ck_supplier_contact_valid_source",
        "supplier_contact",
        "source IN ('manual', 'email', 'csv', 'graph', 'inbound')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_supplier_contact_valid_source", "supplier_contact", type_="check")
    op.create_check_constraint(
        "ck_supplier_contact_valid_source",
        "supplier_contact",
        "source IN ('manual', 'email', 'csv', 'graph')",
    )
    op.drop_column("supplier_contact", "seen_count")
