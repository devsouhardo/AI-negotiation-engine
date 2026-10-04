"""Let tenant deletion erase the tenant's price history (issue #576).

0191 revoked DELETE on ``price_observation`` from ``apron_app`` so price history
stays append-only, but the rows hold NOT NULL foreign keys to ``tenant`` and
``supplier``: ``tenant_delete`` could not remove the tenant, and the DPA
promises deletion on termination. Rather than widen the grant, this adds one
SECURITY DEFINER function the runtime role may call. It deletes only rows of the
tenant in the transaction's ``app.tenant_id`` and refuses unless that tenant
has a completed export from the last 24 hours, the same precondition
``app/jobs/tenant_delete.py`` checks (``EXPORT_FRESHNESS``).
"""

import os
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0576_erase_price_observations"
down_revision: str | None = "0567_job_priority"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The body names tenant tables; app/db/guard.py matches table names in raw
    # SQL, so this needs the same bypass as 0235_evidence's trigger function.
    previous_allow_unscoped = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute(
            """
            CREATE FUNCTION erase_tenant_price_observations()
            RETURNS bigint
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = public, pg_temp
            AS $$
            DECLARE
                target uuid := NULLIF(current_setting('app.tenant_id', true), '')::uuid;
                erased bigint;
            BEGIN
                IF target IS NULL THEN
                    RAISE EXCEPTION 'erase_tenant_price_observations: no tenant context';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM tenant_export
                    WHERE tenant_id = target
                      AND status = 'completed'
                      AND storage_key IS NOT NULL
                      AND created_at >= now() - interval '24 hours'
                ) THEN
                    RAISE EXCEPTION 'erase_tenant_price_observations: no fresh export';
                END IF;
                DELETE FROM price_observation WHERE tenant_id = target;
                GET DIAGNOSTICS erased = ROW_COUNT;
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
    op.execute("REVOKE ALL ON FUNCTION erase_tenant_price_observations() FROM PUBLIC")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT EXECUTE ON FUNCTION erase_tenant_price_observations() TO apron_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS erase_tenant_price_observations()")
