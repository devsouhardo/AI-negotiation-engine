"""Let a buyer upload an item list as its own document kind (#772).

``item_list`` is set only by a person at upload; the classifier never proposes it.
No new table, so no RLS change.
"""

import os
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0772_document_item_list_kind"
down_revision: str | None = "0759_observation_pack_attach"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KINDS = "'quote', 'invoice', 'contract', 'po', 'email', 'other', 'unknown'"


def upgrade() -> None:
    op.drop_constraint("ck_document_valid_kind", "document", type_="check")
    op.create_check_constraint(
        "ck_document_valid_kind", "document", f"kind IN ({_KINDS}, 'item_list')"
    )


def downgrade() -> None:
    # A cross-tenant data step, so it bypasses the statement guard like every migration
    # data step (see app/migrations/README.md).
    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute("UPDATE document SET kind = 'other' WHERE kind = 'item_list'")
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous
    op.drop_constraint("ck_document_valid_kind", "document", type_="check")
    op.create_check_constraint("ck_document_valid_kind", "document", f"kind IN ({_KINDS})")
