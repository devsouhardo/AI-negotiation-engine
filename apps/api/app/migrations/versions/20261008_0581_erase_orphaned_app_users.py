"""Let tenant deletion erase the people who belonged only to that tenant (issue #581).

``app_user`` is not tenant-scoped: one person may belong to several tenants. Under
RLS ``tenant_delete`` sees only the deleted tenant's ``membership`` rows, so it
cannot tell whether a member still belongs elsewhere. This SECURITY DEFINER
function can. It runs only inside a tenant deletion (the transaction's
``app.tenant_id`` names a tenant whose row is already gone), deletes each
candidate with no membership left anywhere, and keeps one that another tenant's
rows still reference (an approval they decided there before leaving).
"""

import os
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0581_erase_orphaned_app_users"
down_revision: str | None = "0672_observation_mapping"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The body names tenant tables; app/db/guard.py matches table names in raw
    # SQL, so this needs the same bypass as 0576.
    previous_allow_unscoped = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute(
            """
            CREATE FUNCTION erase_orphaned_app_users(candidates uuid[])
            RETURNS bigint
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = public, pg_temp
            AS $$
            DECLARE
                target uuid := NULLIF(current_setting('app.tenant_id', true), '')::uuid;
                candidate uuid;
                deleted bigint;
                erased bigint := 0;
            BEGIN
                IF target IS NULL THEN
                    RAISE EXCEPTION 'erase_orphaned_app_users: no tenant context';
                END IF;
                IF EXISTS (SELECT 1 FROM tenant WHERE id = target) THEN
                    RAISE EXCEPTION 'erase_orphaned_app_users: the tenant is not deleted';
                END IF;
                FOREACH candidate IN ARRAY candidates LOOP
                    CONTINUE WHEN EXISTS (SELECT 1 FROM membership WHERE user_id = candidate);
                    BEGIN
                        DELETE FROM app_user WHERE id = candidate;
                        GET DIAGNOSTICS deleted = ROW_COUNT;
                        erased := erased + deleted;
                    EXCEPTION WHEN foreign_key_violation THEN
                        NULL;
                    END;
                END LOOP;
                RETURN erased;
            END;
            $$;
            """
        )
    finally:
        if previous_allow_unscoped is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous_allow_unscoped
    op.execute("REVOKE ALL ON FUNCTION erase_orphaned_app_users(uuid[]) FROM PUBLIC")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT EXECUTE ON FUNCTION erase_orphaned_app_users(uuid[]) TO apron_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS erase_orphaned_app_users(uuid[])")
