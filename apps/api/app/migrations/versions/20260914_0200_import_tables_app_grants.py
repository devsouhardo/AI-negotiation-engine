"""Grant the runtime role apron_app access to the three import tables.

0198 and 0199 created import_mapping, import_run and import_row with their
RLS policies but, unlike 0196/0197's tenant_export and tenant_deletion_log,
never granted apron_app row access on them. Connected as the bootstrap
superuser (which bypasses grants entirely) every test passed; connected as
the real runtime role, every /import-mappings and /imports request would
fail with permission denied. Same conditional pattern as 0197.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0200_import_tables_app_grants"
down_revision: str | None = "0199_import_run"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON import_mapping TO apron_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON import_run TO apron_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON import_row TO apron_app;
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
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                REVOKE SELECT, INSERT, UPDATE, DELETE ON import_mapping FROM apron_app;
                REVOKE SELECT, INSERT, UPDATE, DELETE ON import_run FROM apron_app;
                REVOKE SELECT, INSERT, UPDATE, DELETE ON import_row FROM apron_app;
            END IF;
        END
        $$;
        """
    )
