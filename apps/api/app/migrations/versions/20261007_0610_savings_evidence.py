"""Let savings events cite the supplier's acceptance and the realizing source (issue #610).

Evidence may now quote a negotiation message or an uploaded document, and a link
may play the ``acceptance`` or ``realization`` role. Only CHECK constraints change.
"""

import os
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0610_savings_evidence"
down_revision: str | None = "0597_dismiss_nothing_to_extract"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_SOURCES = (
    "'price_observation', 'quote_line', 'invoice_line', 'contract_constraint', 'document_chunk'"
)
_NEW_SOURCES = f"{_OLD_SOURCES}, 'negotiation_message', 'document'"
_OLD_ROLES = "'baseline', 'quote', 'contract', 'assumption', 'calc'"
_NEW_ROLES = f"{_OLD_ROLES}, 'acceptance', 'realization'"


def _replace(sources: str, roles: str) -> None:
    op.drop_constraint("ck_evidence_valid_source_type", "evidence", type_="check")
    op.create_check_constraint(
        "ck_evidence_valid_source_type", "evidence", f"source_type IN ({sources})"
    )
    op.drop_constraint("ck_evidence_link_valid_role", "evidence_link", type_="check")
    op.create_check_constraint("ck_evidence_link_valid_role", "evidence_link", f"role IN ({roles})")


def upgrade() -> None:
    _replace(_NEW_SOURCES, _NEW_ROLES)


def downgrade() -> None:
    # A cross-tenant delete, so it bypasses the statement guard the way every
    # migration data step does (see ``app/migrations/README.md``).
    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute(
            "DELETE FROM evidence_link WHERE role IN ('acceptance', 'realization') "
            "OR evidence_id IN (SELECT id FROM evidence "
            "WHERE source_type IN ('negotiation_message', 'document'))"
        )
        op.execute("DELETE FROM evidence WHERE source_type IN ('negotiation_message', 'document')")
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous
    _replace(_OLD_SOURCES, _OLD_ROLES)
