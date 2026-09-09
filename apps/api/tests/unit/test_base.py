from decimal import Decimal
from typing import Annotated, Any, cast

from app.db.base import Base, Money, TenantMixin, uuid7
from sqlalchemy import Numeric, Table
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Mapped, mapped_column


def test_uuid7_is_version_7_and_monotonic() -> None:
    identifiers = [uuid7() for _ in range(1_000)]

    assert all(identifier.version == 7 for identifier in identifiers)
    assert identifiers == sorted(identifiers)


def test_money_annotation_is_numeric_18_6() -> None:
    class MoneyProbe(Base):
        __tablename__ = "money_probe"

        amount: Mapped[Money]

    try:
        column_type = cast("Numeric[Any]", MoneyProbe.__table__.c.amount.type)
        assert column_type.compile(dialect=postgresql.dialect()) == "NUMERIC(18, 6)"  # type: ignore[no-untyped-call]
    finally:
        Base.metadata.remove(cast("Table", MoneyProbe.__table__))


def test_tenant_mixin_adds_indexed_tenant_id() -> None:
    class TenantProbe(TenantMixin, Base):
        __tablename__ = "tenant_probe"

        value: Mapped[Annotated[Decimal, mapped_column(Numeric(18, 6))]]

    try:
        tenant_column = TenantProbe.__table__.c.tenant_id
        assert tenant_column.nullable is False
        assert tenant_column.index is True
    finally:
        Base.metadata.remove(cast("Table", TenantProbe.__table__))
