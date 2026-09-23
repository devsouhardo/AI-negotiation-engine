"""Create rate_limit: Postgres-backed token buckets for the rate-limit middleware.

No tenant_id column and no RLS policy: the middleware writes here before a
request's tenant is known (or ever, for an unauthenticated caller keyed by
IP), so ``bucket_key`` carries the scope itself (``tenant:<org_id>`` or
``ip:<address>``) instead of a real tenant relationship. See issue 279 and
app/models/rate_limit.py.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0279_rate_limit"
down_revision: str | None = "0205_document_chunk_text_sha256"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rate_limit",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("bucket_key", sa.Text(), nullable=False),
        sa.Column("tokens", sa.Numeric(10, 4), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_rate_limit"),
        sa.UniqueConstraint("bucket_key", name="uq_rate_limit_bucket_key"),
    )

    # New tables created after migration 0189 are not covered by
    # apron_migrate's default privileges (those only reach objects that role
    # itself created); apron_app needs an explicit grant in this same
    # revision, same as 0202/0265/0266 -- see signals/rls-role-bypasses-rls.md.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON rate_limit TO apron_app;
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
                REVOKE SELECT, INSERT, UPDATE, DELETE ON rate_limit FROM apron_app;
            END IF;
        END
        $$;
        """
    )
    op.drop_table("rate_limit")
