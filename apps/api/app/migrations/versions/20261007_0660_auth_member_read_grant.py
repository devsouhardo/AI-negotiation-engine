"""Grant apron_app read-only access to auth.member for per-request role checks (#660).

Revision ID: 0660_auth_member_read_grant
Revises: 0633_approval_subject_snapshot
Create Date: 2026-10-07
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0660_auth_member_read_grant"
down_revision: str | None = "0633_approval_subject_snapshot"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app')
               AND to_regclass('auth.member') IS NOT NULL
               AND has_schema_privilege(current_user, 'auth', 'USAGE WITH GRANT OPTION')
               AND has_table_privilege(current_user, 'auth.member', 'SELECT WITH GRANT OPTION') THEN
                GRANT USAGE ON SCHEMA auth TO apron_app;
                GRANT SELECT ON auth.member TO apron_app;
            ELSE
                RAISE NOTICE 'auth.member read grant skipped: granted by auth service';
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app')
               AND to_regclass('auth.member') IS NOT NULL
               AND has_schema_privilege(current_user, 'auth', 'USAGE WITH GRANT OPTION')
               AND has_table_privilege(current_user, 'auth.member', 'SELECT WITH GRANT OPTION') THEN
                REVOKE SELECT ON auth.member FROM apron_app;
                REVOKE USAGE ON SCHEMA auth FROM apron_app;
            END IF;
        END
        $$;
        """
    )
