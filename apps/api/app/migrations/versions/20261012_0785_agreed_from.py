"""Record the date an agreed price takes effect on its negotiation (issue #785).

Accepting a supplier's counter now waits on an approval; once approved, the
negotiation carries the date the agreed price starts ("Agreed 4.620/unit from
Nov 1"). The column is on ``negotiation``, whose RLS policy already covers it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0785_agreed_from"
down_revision: str | None = "0772_document_item_list_kind"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("negotiation", sa.Column("agreed_from", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("negotiation", "agreed_from")
