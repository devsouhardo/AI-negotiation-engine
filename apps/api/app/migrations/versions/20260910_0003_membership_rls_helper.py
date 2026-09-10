"""Re-apply membership's isolation policy through the shared helper.

Revision 0002 shipped the policy as inline SQL. Databases that already ran that
version carry the old bare-cast policy, so this revision drops whatever is there
and re-creates it from app/migrations/rls.py, which is now also what 0002 itself
calls. A database migrated either way ends up with the same policy.

Downgrading this revision leaves membership with row-level security off. That is
deliberate: membership only exists between 0002 and 0003, and 0002's own
downgrade drops the table.

Revision ID: 0003
Revises: 0002
Create Date: 2026-09-10
"""

from collections.abc import Sequence

from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The inline policy 0002 used to create carries the same name, so this drops it.
    disable_tenant_rls(op, "membership")
    enable_tenant_rls(op, "membership")


def downgrade() -> None:
    disable_tenant_rls(op, "membership")
