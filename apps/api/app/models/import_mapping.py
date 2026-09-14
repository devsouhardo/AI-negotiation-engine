"""Per-tenant, per-template saved column mappings for tabular imports."""

from enum import StrEnum
from typing import Self
from uuid import UUID

from sqlalchemy import CHAR, CheckConstraint, ForeignKey, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class Template(StrEnum):
    """The three tabular sources the ledger accepts."""

    PO = "po"
    INVOICE = "invoice"
    ITEM_MASTER = "item_master"


class TaxConvention(StrEnum):
    """How a mapped file's prices relate to tax; the schema never defaults this."""

    EXCLUSIVE = "exclusive"
    INCLUSIVE = "inclusive"
    PER_ROW = "per_row"


class ImportMapping(TenantMixin, TimestampMixin, Base):
    """A saved, validated column mapping for one tenant and template."""

    __tablename__ = "import_mapping"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    column_map: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False, default=dict)
    tax_convention: Mapped[str] = mapped_column(Text, nullable=False)
    currency_default: Mapped[str | None] = mapped_column(CHAR(3), nullable=True)
    site_default: Mapped[UUID | None] = mapped_column(ForeignKey("site.id"), nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_import_mapping_tenant_name"),
        CheckConstraint("template IN ('po', 'invoice', 'item_master')", name="valid_template"),
        CheckConstraint(
            "tax_convention IN ('exclusive', 'inclusive', 'per_row')",
            name="valid_tax_convention",
        ),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- every keyword is a distinct persisted column
        cls,
        *,
        tenant_id: UUID,
        name: str,
        template: str,
        column_map: dict[str, str],
        tax_convention: str,
        currency_default: str | None = None,
        site_default: UUID | None = None,
    ) -> Self:
        """Build a mapping row with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            name=name,
            template=template,
            column_map=dict(column_map),
            tax_convention=tax_convention,
            currency_default=currency_default,
            site_default=site_default,
        )


__all__ = ["ImportMapping", "TaxConvention", "Template"]
