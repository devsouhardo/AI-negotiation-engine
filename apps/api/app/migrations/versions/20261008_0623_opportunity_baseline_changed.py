"""Flag negotiating opportunities whose baseline no longer holds the saving (#623).

Adds ``opportunity.baseline_changed_at`` and the ``baseline_changed`` review kind.
The opportunity table keeps its existing RLS policy; no new table.
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0623_baseline_changed"
down_revision: str | None = "0660_auth_member_read_grant"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KINDS = (
    "'low_confidence_extraction', 'item_match', 'pack_unresolved', "
    "'tax_unresolved', 'sender_mismatch', 'firewall_blocked', 'fabricated_number', "
    "'retention_blocked', 'contract_renewal', 'contract_expiry', 'assumption'"
)


# 0006 named it "ck_review_item_valid_kind"; the naming convention prefixed it again.
def _kind_check(extra: str) -> None:
    op.drop_constraint("ck_review_item_valid_kind", "review_item", type_="check")
    op.create_check_constraint(
        "ck_review_item_valid_kind", "review_item", f"kind IN ({_KINDS}{extra}, 'other')"
    )


def upgrade() -> None:
    op.add_column(
        "opportunity",
        sa.Column("baseline_changed_at", sa.DateTime(timezone=True), nullable=True),
    )
    _kind_check(", 'baseline_changed'")


def downgrade() -> None:
    # A cross-tenant data step, so it bypasses the statement guard the way every
    # migration data step does (see ``app/migrations/README.md``).
    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute("DELETE FROM review_item WHERE kind = 'baseline_changed'")
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous
    _kind_check("")
    op.drop_column("opportunity", "baseline_changed_at")
