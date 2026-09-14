"""Provision database roles and default privileges for application and migration isolation.

Runs either as ``apron_migrate`` (staging, production, where the bootstrap SQL in
``infra/postgres/init-prod.sh`` / ``docs/runbooks/database.md`` already created the roles and
assigned ownership) or as a superuser (local, CI). Both may run ``ALTER DEFAULT PRIVILEGES FOR
ROLE apron_migrate``. No passwords, no ``LOGIN``, no ownership, and no ``BYPASSRLS`` here: those
properties are asserted only by the bootstrap SQL, never by an Alembic revision, so this migration
is safe to run against a database where ``apron_app``/``apron_migrate`` do not otherwise exist.

Revision ID: 0189_roles_and_grants
Revises: 0188_site
Create Date: 2026-09-14
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0189_roles_and_grants"
down_revision: str | None = "0188_site"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Roles may already exist (production, created by the bootstrap SQL) or not (local, CI).
    # PostgreSQL has no CREATE ROLE IF NOT EXISTS, so use guarded DO blocks. NOLOGIN here: the
    # bootstrap SQL adds LOGIN and a password where the role needs to authenticate.
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                CREATE ROLE apron_app;
            END IF;
            IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_migrate') THEN
                CREATE ROLE apron_migrate;
            END IF;
        END
        $$;
        """
    )

    op.execute("GRANT USAGE ON SCHEMA public TO apron_app")

    # Default privileges: future tables/sequences created by apron_migrate in public
    # automatically grant apron_app CRUD. Only covers objects created after this runs.
    op.execute(
        """
        ALTER DEFAULT PRIVILEGES FOR ROLE apron_migrate IN SCHEMA public
            GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO apron_app
        """
    )
    op.execute(
        """
        ALTER DEFAULT PRIVILEGES FOR ROLE apron_migrate IN SCHEMA public
            GRANT USAGE, SELECT ON SEQUENCES TO apron_app
        """
    )

    # Existing tables and sequences.
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO apron_app")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO apron_app")


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_migrate') THEN
                    ALTER DEFAULT PRIVILEGES FOR ROLE apron_migrate IN SCHEMA public
                        REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM apron_app;
                    ALTER DEFAULT PRIVILEGES FOR ROLE apron_migrate IN SCHEMA public
                        REVOKE USAGE, SELECT ON SEQUENCES FROM apron_app;
                END IF;
                REVOKE SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public FROM apron_app;
                REVOKE USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public FROM apron_app;
                REVOKE USAGE ON SCHEMA public FROM apron_app;
            END IF;
        END
        $$;
        """
    )
