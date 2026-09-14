"""Rename two check constraints from bare words to their fully-qualified form.

``invoice_line``'s sign check and ``contract``'s date-ordering check were both
declared with a bare literal ``name=`` (``sign``, ``dates``) in their source
migrations (``20260913_0182_invoice.py``, ``20260910_0007_contract.py``)
instead of this codebase's ``ck_<table>_<name>`` convention. In practice
those source migrations run through ``op.create_table``, which picks up
``Base.metadata``'s naming convention (``"ck": "ck_%(table_name)s_%(constraint_name)s"``)
and already produces ``ck_invoice_line_sign`` / ``ck_contract_dates`` in the
real database -- confirmed against a freshly migrated database before writing
this revision. The renames below are guarded so this revision is a safe no-op
wherever that is already true, and still does the rename on any database that
somehow ended up with the literal bare name.

Revision ID: 0192_constraint_renames
Revises: 0191_role_grants_privilege
Create Date: 2026-09-14
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0192_constraint_renames"
down_revision: str | None = "0191_role_grants_privilege"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rename_constraint(table: str, from_name: str, to_name: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT FROM pg_constraint
                WHERE conrelid = '{table}'::regclass AND conname = '{from_name}'
            ) THEN
                ALTER TABLE {table} RENAME CONSTRAINT "{from_name}" TO "{to_name}";
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    _rename_constraint("invoice_line", "sign", "ck_invoice_line_sign")
    _rename_constraint("contract", "dates", "ck_contract_dates")


def downgrade() -> None:
    _rename_constraint("contract", "ck_contract_dates", "dates")
    _rename_constraint("invoice_line", "ck_invoice_line_sign", "sign")
