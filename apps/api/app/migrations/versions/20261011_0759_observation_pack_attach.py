"""Let a mapped price observation with no pack take its supplier item's pack once (#759).

A supplier item mapped onto an existing canonical item without a pack copied
``item_pack_id = NULL`` onto its observations, which then stayed blocked for
good. ``price_observation`` stays append-only; on top of 0672's exception, a
mapped row's ``item_pack_id`` may now go from NULL to a pack while its
``canonical_item_id`` stays put. A pack once set never changes. The service
writes a ``price_observation.pack_attach`` audit row for every such attach.
No new table, so no RLS change.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0759_observation_pack_attach"
down_revision: str | None = "0754_negotiation_draft_job"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The fact columns 0672 freezes; copied, since migrations cannot import each other.
_FIXED = (
    "id",
    "tenant_id",
    "supplier_id",
    "source_type",
    "source_id",
    "observed_at",
    "quoted_price",
    "quoted_unit",
    "quantity",
    "currency",
    "tax_included",
    "tax_rate",
    "freight_amount",
    "incoterm",
    "payment_terms",
    "site_id",
    "created_at",
)


def _row(prefix: str) -> str:
    return "ROW(" + ", ".join(f"{prefix}.{column}" for column in _FIXED) + ")"


def _guard(mapped_rule: str) -> None:
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION price_observation_immutable_guard()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF {_row("OLD")} IS DISTINCT FROM {_row("NEW")} THEN
                RAISE EXCEPTION 'price_observation is append-only';
            END IF;
            IF OLD.canonical_item_id IS NOT NULL AND ({mapped_rule}) THEN
                RAISE EXCEPTION 'price_observation is append-only';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )


def upgrade() -> None:
    _guard(
        "NEW.canonical_item_id IS DISTINCT FROM OLD.canonical_item_id"
        " OR (OLD.item_pack_id IS NOT NULL"
        " AND NEW.item_pack_id IS DISTINCT FROM OLD.item_pack_id)"
    )


def downgrade() -> None:
    _guard(
        "ROW(OLD.canonical_item_id, OLD.item_pack_id)"
        " IS DISTINCT FROM ROW(NEW.canonical_item_id, NEW.item_pack_id)"
    )
