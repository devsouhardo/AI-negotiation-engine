"""Create tenant sites and connect sites to priced lines."""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.base import uuid7
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0188_site"
down_revision: str | None = "0186_negotiation_savings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_PRICED_LINE_TABLES = (
    "price_observation",
    "purchase_order_line",
    "invoice_line",
    "quote_line",
)


def _backfill_sites_and_lines() -> None:
    """Create defaults for single-site tenants and assign existing priced lines."""

    previous = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        connection = op.get_bind()
        tenant_ids = connection.execute(
            sa.text("SELECT tenant_id FROM tenant_settings WHERE single_site IS TRUE")
        ).scalars()
        defaults = [
            {
                "id": uuid7(),
                "tenant_id": tenant_id,
                "name": "Default",
                "country": "US",
            }
            for tenant_id in tenant_ids
        ]
        if defaults:
            connection.execute(
                sa.text(
                    """
                    INSERT INTO site (id, tenant_id, name, country, is_default, address)
                    VALUES (:id, :tenant_id, :name, :country, TRUE, NULL)
                    """
                ),
                defaults,
            )

        site = sa.table(
            "site",
            sa.column("id"),
            sa.column("tenant_id"),
            sa.column("is_default"),
        )
        settings = sa.table(
            "tenant_settings",
            sa.column("tenant_id"),
            sa.column("single_site"),
        )
        for table in _PRICED_LINE_TABLES:
            line = sa.table(table, sa.column("site_id"), sa.column("tenant_id"))
            connection.execute(
                line.update()
                .where(
                    line.c.tenant_id == settings.c.tenant_id,
                    site.c.tenant_id == settings.c.tenant_id,
                    site.c.is_default.is_(True),
                    settings.c.single_site.is_(True),
                )
                .values(site_id=site.c.id)
            )
    finally:
        if previous is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous


def upgrade() -> None:
    op.add_column(
        "tenant_settings",
        sa.Column(
            "compare_across_sites", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.create_table(
        "site",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("country", sa.CHAR(2), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("address", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_site_tenant_id_tenant"),
        sa.PrimaryKeyConstraint("id", name="pk_site"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_site_tenant_name"),
    )
    op.create_index("ix_site_tenant_id", "site", ["tenant_id"])
    op.create_index(
        "uq_site_tenant_default",
        "site",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )

    _backfill_sites_and_lines()

    for table in _PRICED_LINE_TABLES:
        op.create_foreign_key(
            f"fk_{table}_site_id_site",
            table,
            "site",
            ["site_id"],
            ["id"],
        )
        op.create_index(f"ix_{table}_site_id", table, ["site_id"])
    enable_tenant_rls(op, "site")


def downgrade() -> None:
    disable_tenant_rls(op, "site")
    for table in reversed(_PRICED_LINE_TABLES):
        op.drop_index(f"ix_{table}_site_id", table_name=table)
        op.drop_constraint(f"fk_{table}_site_id_site", table_name=table, type_="foreignkey")
    op.drop_index("uq_site_tenant_default", table_name="site")
    op.drop_index("ix_site_tenant_id", table_name="site")
    op.drop_table("site")
    op.drop_column("tenant_settings", "compare_across_sites")
