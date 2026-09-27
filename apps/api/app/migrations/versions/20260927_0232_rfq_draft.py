"""Let a negotiation_message stand alone as an RFQ draft (#232).

An RFQ draft has no negotiation yet: ``negotiation_id`` becomes nullable and
``rfq_id``/``supplier_id`` are added so a message can be addressed to a
supplier directly. The unique constraint is what makes draft creation
idempotent per ``(rfq_id, supplier_id)``.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0232_rfq_draft"
down_revision: str | None = "0281_review_item_audience"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("negotiation_message", "negotiation_id", nullable=True)
    op.add_column("negotiation_message", sa.Column("supplier_id", sa.Uuid(), nullable=True))
    op.add_column("negotiation_message", sa.Column("rfq_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_negotiation_message_supplier_id_supplier",
        "negotiation_message",
        "supplier",
        ["supplier_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_negotiation_message_rfq_id_rfq",
        "negotiation_message",
        "rfq",
        ["rfq_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_negotiation_message_rfq_id", "negotiation_message", ["rfq_id"])
    op.create_unique_constraint(
        "uq_negotiation_message_rfq_supplier", "negotiation_message", ["rfq_id", "supplier_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_negotiation_message_rfq_supplier", "negotiation_message", type_="unique")
    op.drop_index("ix_negotiation_message_rfq_id", table_name="negotiation_message")
    op.drop_constraint(
        "fk_negotiation_message_rfq_id_rfq", "negotiation_message", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_negotiation_message_supplier_id_supplier", "negotiation_message", type_="foreignkey"
    )
    op.drop_column("negotiation_message", "rfq_id")
    op.drop_column("negotiation_message", "supplier_id")
    op.alter_column("negotiation_message", "negotiation_id", nullable=False)
