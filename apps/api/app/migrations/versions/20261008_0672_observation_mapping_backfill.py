"""Let an unmapped price observation take its catalog item's mapping once (#672).

``price_observation`` stays append-only. The single exception: a row imported
before its catalog item was mapped (``canonical_item_id IS NULL``) may receive
``canonical_item_id`` and ``item_pack_id`` when a person or the matcher links
the catalog item. Once set, both are immutable again. No new table, so no RLS
change.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0672_observation_mapping"
down_revision: str | None = "0623_baseline_changed"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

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
_MAPPING = ("canonical_item_id", "item_pack_id")


def _row(prefix: str, columns: Sequence[str]) -> str:
    return "ROW(" + ", ".join(f"{prefix}.{column}" for column in columns) + ")"


def _guard(body: str) -> None:
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION price_observation_immutable_guard()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
{body}
            RETURN NEW;
        END;
        $$;
        """
    )


def upgrade() -> None:
    _guard(
        f"""
            IF {_row("OLD", _FIXED)} IS DISTINCT FROM {_row("NEW", _FIXED)} THEN
                RAISE EXCEPTION 'price_observation is append-only';
            END IF;
            IF OLD.canonical_item_id IS NOT NULL
               AND {_row("OLD", _MAPPING)} IS DISTINCT FROM {_row("NEW", _MAPPING)} THEN
                RAISE EXCEPTION 'price_observation is append-only';
            END IF;"""
    )


def downgrade() -> None:
    columns = (*_FIXED[:2], "canonical_item_id", *_FIXED[2:8], "item_pack_id", *_FIXED[8:])
    _guard(
        f"""
            IF {_row("OLD", columns)} IS DISTINCT FROM {_row("NEW", columns)} THEN
                RAISE EXCEPTION 'price_observation is append-only';
            END IF;"""
    )
