"""Append-only supplier score history, defined as a Core table.

Kept as a plain ``Table`` rather than a declarative model: the history has no
request-facing CRUD surface, only inserts from the nightly job. It still
lives here (not in ``services/``) so ``app.models`` importing it is enough
for Alembic autogenerate to see it, matching every other table's schema
source of truth.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Index, Table, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql.sqltypes import Numeric

from app.db.base import Base

supplier_score_history = Table(
    "supplier_score_history",
    Base.metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "tenant_id",
        Uuid(),
        ForeignKey(
            "tenant.id",
            name="fk_supplier_score_history_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        nullable=False,
    ),
    Column(
        "supplier_id",
        Uuid(),
        ForeignKey(
            "supplier.id",
            name="fk_supplier_score_history_supplier_id_supplier",
            ondelete="CASCADE",
        ),
        nullable=False,
    ),
    Column("scored_at", DateTime(timezone=True), nullable=False),
    Column("score", Numeric(5, 2), nullable=True),
    Column("components", JSONB, nullable=False),
    Index(
        "ix_supplier_score_history_tenant_supplier_scored_at",
        "tenant_id",
        "supplier_id",
        "scored_at",
    ),
    extend_existing=True,
)
