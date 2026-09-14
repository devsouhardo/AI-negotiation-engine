"""Undo 0189's blanket grant on two append-only tables for the real runtime role.

``audit_log`` and ``price_observation`` are both append-only, immutable-by-trigger
tables. 0189_roles_and_grants granted ``SELECT, INSERT, UPDATE, DELETE`` on every
public table to ``apron_app``, which undid the least-privilege intent of
0004_audit_log (revoked ``UPDATE, DELETE`` from the legacy role ``app``) and
0008_price_observation (revoked ``DELETE`` from the legacy role ``app``). This
revision applies the same revokes against the real runtime role, ``apron_app``.

Revision ID: 0191_role_grants_privilege
Revises: 0190_is_operator_default
Create Date: 2026-09-14
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0191_role_grants_privilege"
down_revision: str | None = "0190_is_operator_default"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # apron_app may not exist in every environment (this migration also runs
    # against local/CI databases that never provisioned it).
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                REVOKE DELETE, UPDATE ON audit_log FROM apron_app;
                REVOKE DELETE ON price_observation FROM apron_app;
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
                GRANT DELETE, UPDATE ON audit_log TO apron_app;
                GRANT DELETE ON price_observation TO apron_app;
            END IF;
        END
        $$;
        """
    )
