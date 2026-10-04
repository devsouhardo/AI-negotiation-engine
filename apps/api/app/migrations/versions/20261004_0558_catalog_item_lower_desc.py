"""Index catalog_item on (tenant_id, supplier_id, lower(description)) (issue #558).

The tabular import matches a row without a SKU by
``lower(catalog_item.description) = :description`` within one supplier; without
this index that scan filters every catalog item in the tenant.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0558_catalog_item_lower_desc"
down_revision: str | None = "0267_recommendation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_catalog_item_tenant_supplier_lower_description",
        "catalog_item",
        ["tenant_id", "supplier_id", sa.text("lower(description)")],
    )


def downgrade() -> None:
    op.drop_index("ix_catalog_item_tenant_supplier_lower_description", table_name="catalog_item")
