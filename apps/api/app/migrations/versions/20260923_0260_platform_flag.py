"""Create the global platform_flag table; allow tenant_settings.autonomy_level = 3.

``platform_flag`` is exempt from RLS by construction: it has no ``tenant_id``
because a flag such as ``GATES_PASSED`` is a platform-wide fact set by the
production-gates script (#294), never tenant data. Level 3 is accepted by the
database from here on; the application refuses it unless that flag is set,
and level 4 stays refused by the constraint.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0260_platform_flag"
down_revision: str | None = "0266_send_attempt"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONSTRAINT = "ck_tenant_settings_autonomy_mvp_range"


def upgrade() -> None:
    op.create_table(
        "platform_flag",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("value", sa.dialects.postgresql.JSONB(), nullable=False),
        sa.Column("set_by", sa.Text(), nullable=True),
        sa.Column(
            "set_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("name", name="pk_platform_flag"),
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON platform_flag TO apron_app;
            END IF;
        END
        $$;
        """
    )

    op.drop_constraint(_CONSTRAINT, "tenant_settings", type_="check")
    op.create_check_constraint(_CONSTRAINT, "tenant_settings", "autonomy_level BETWEEN 0 AND 3")


def downgrade() -> None:
    # Deliberately no data fix-up: a tenant at level 3 makes this constraint
    # fail rather than being silently lowered by a rollback.
    op.drop_constraint(_CONSTRAINT, "tenant_settings", type_="check")
    op.create_check_constraint(_CONSTRAINT, "tenant_settings", "autonomy_level BETWEEN 0 AND 2")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                REVOKE SELECT, INSERT, UPDATE, DELETE ON platform_flag FROM apron_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_table("platform_flag")
