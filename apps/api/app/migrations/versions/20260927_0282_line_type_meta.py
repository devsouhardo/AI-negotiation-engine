"""Persist line classification provenance."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0282_line_type_meta"
down_revision: str | None = "0514_quote_line_fx"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("quote_line", "invoice_line"):
        op.add_column(
            table,
            sa.Column(
                "meta",
                JSONB,
                server_default=sa.text("'{}'::jsonb"),
                nullable=False,
            ),
        )


def downgrade() -> None:
    for table in ("invoice_line", "quote_line"):
        op.drop_column(table, "meta")
