"""Give app_user.is_operator a server-side default so raw SQL writers can't skip it.

Revision ID: 0190_is_operator_default
Revises: 0189_roles_and_grants
Create Date: 2026-09-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0190_is_operator_default"
down_revision: str | None = "0189_roles_and_grants"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("app_user", "is_operator", server_default=sa.false())


def downgrade() -> None:
    op.alter_column("app_user", "is_operator", server_default=None)
