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


# Production migrates as apron_migrate, which has no USAGE on schema auth: naming
# auth.member there (to_regclass, has_table_privilege) raises instead of answering
# false, and that failed the v0.1.10 deploy. So the schema check comes first, through
# the catalog, and the table is named only once the role may see it. Where it may not,
# the auth service's own migration has granted the read already.
GRANT_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app')
       AND EXISTS (SELECT FROM pg_catalog.pg_namespace WHERE nspname = 'auth')
       AND has_schema_privilege(current_user, 'auth', 'USAGE WITH GRANT OPTION') THEN
        IF to_regclass('auth.member') IS NOT NULL
           AND has_table_privilege(current_user, 'auth.member', 'SELECT WITH GRANT OPTION') THEN
            GRANT USAGE ON SCHEMA auth TO apron_app;
            GRANT SELECT ON auth.member TO apron_app;
            RETURN;
        END IF;
    END IF;
    RAISE NOTICE 'auth.member read grant skipped: granted by auth service';
END
$$;
"""

REVOKE_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app')
       AND EXISTS (SELECT FROM pg_catalog.pg_namespace WHERE nspname = 'auth')
       AND has_schema_privilege(current_user, 'auth', 'USAGE WITH GRANT OPTION') THEN
        IF to_regclass('auth.member') IS NOT NULL
           AND has_table_privilege(current_user, 'auth.member', 'SELECT WITH GRANT OPTION') THEN
            REVOKE SELECT ON auth.member FROM apron_app;
            REVOKE USAGE ON SCHEMA auth FROM apron_app;
        END IF;
    END IF;
END
$$;
"""


def upgrade() -> None:
    op.execute(GRANT_SQL)


def downgrade() -> None:
    op.execute(REVOKE_SQL)
