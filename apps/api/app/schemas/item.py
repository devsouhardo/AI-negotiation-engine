"""Canonical item, pack, and catalog-item API schemas."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.base import NulFreeModel, Numeric18_6
from app.schemas.review import NewCanonicalItem, NewPack


class CanonicalItemCreate(NulFreeModel):
    """Fields accepted when creating a canonical item."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    base_unit: str = Field(min_length=1)
    category: str | None = None


class CanonicalItemUpdate(NulFreeModel):
    """Fields accepted when updating mutable canonical-item attributes."""

    model_config = ConfigDict(extra="forbid")

    declared_annual_volume: Numeric18_6 | None = Field(default=None, ge=0)
    name: str | None = Field(default=None, min_length=1)


class ItemPackCreate(NulFreeModel):
    """Fields accepted when adding a pack to a canonical item."""

    model_config = ConfigDict(extra="forbid")

    pack_name: str = Field(min_length=1)
    units_per_pack: Numeric18_6 | None = Field(default=None, gt=0)


class PackConfirm(BaseModel):
    """Optional replacement quantity supplied when confirming a pack."""

    model_config = ConfigDict(extra="forbid")

    units_per_pack: Numeric18_6 | None = Field(default=None, gt=0)


class ItemPackOut(BaseModel):
    """Pack returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    canonical_item_id: UUID
    pack_name: str
    units_per_pack: Decimal | None
    confirmed: bool
    confirmed_by: UUID | None
    confirmed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    # Who confirmed it, by name; filled only on the item detail (GET /items/{id}).
    confirmed_by_name: str | None = None


class CanonicalItemOut(BaseModel):
    """Canonical item returned by the API with packs embedded."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    name: str
    base_unit: str
    category: str | None
    declared_annual_volume: Decimal | None
    packs: list[ItemPackOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ItemBaselineOut(BaseModel):
    """The baseline price ``services.baseline.for_item`` selects for one item."""

    price: Decimal
    currency: str
    source: str
    source_reference: str
    observed_at: date
    supplier_id: UUID
    supplier_name: str


class CanonicalItemListOut(CanonicalItemOut):
    """A canonical item as listed: its baseline and how many suppliers carry it."""

    baseline: ItemBaselineOut | None = None
    baseline_reason: str | None = None
    supplier_count: int = 0


class CanonicalItemPage(BaseModel):
    """Offset-paginated canonical item listing."""

    items: list[CanonicalItemListOut]
    total: int
    limit: int
    offset: int


class CatalogItemCreate(NulFreeModel):
    """Fields accepted when creating a supplier catalog item."""

    model_config = ConfigDict(extra="forbid")

    supplier_id: UUID
    supplier_sku: str | None = None
    description: str = Field(min_length=1)
    canonical_item_id: UUID | None = None
    item_pack_id: UUID | None = None


class CatalogItemPatch(BaseModel):
    """Canonical mapping fields accepted when patching a catalog item."""

    model_config = ConfigDict(extra="forbid")

    canonical_item_id: UUID | None = None
    item_pack_id: UUID | None = None


class CatalogItemOut(BaseModel):
    """Catalog item returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    supplier_id: UUID
    supplier_sku: str | None
    description: str
    canonical_item_id: UUID | None
    item_pack_id: UUID | None
    match_confidence: Decimal | None
    match_method: str | None
    created_at: datetime
    updated_at: datetime


__all__ = [
    "CanonicalItemCreate",
    "CanonicalItemListOut",
    "CanonicalItemOut",
    "CanonicalItemPage",
    "CanonicalItemUpdate",
    "CatalogItemCreate",
    "CatalogItemOut",
    "CatalogItemPatch",
    "ItemBaselineOut",
    "ItemPackCreate",
    "ItemPackOut",
    "PackConfirm",
]


class MatchCandidate(BaseModel):
    """One canonical item the matcher proposed, with its similarity score."""

    canonical_item_id: UUID
    name: str
    score: float


class CandidateReject(BaseModel):
    """The canonical item a supplier line is not ("Not this")."""

    model_config = ConfigDict(extra="forbid")

    canonical_item_id: UUID


class UnmappedCatalogItemOut(BaseModel):
    """A catalog item with no canonical item yet, and what the matcher found."""

    id: UUID
    supplier_id: UUID
    supplier_name: str
    supplier_sku: str | None
    description: str
    review_item_id: UUID | None
    candidates: list[MatchCandidate]


class CatalogItemMap(BaseModel):
    """Map a catalog item: pick a canonical item or explicitly create one.

    A picked item takes the supplier's pack too (#759): one of the item's packs
    (``item_pack_id``) or a new one (``new_pack``). Without either, rows priced
    in a pack stay blocked until Confirm pack on their review item.
    """

    model_config = ConfigDict(extra="forbid")

    canonical_item_id: UUID | None = None
    item_pack_id: UUID | None = None
    new_pack: NewPack | None = None
    create_item: NewCanonicalItem | None = None

    @model_validator(mode="after")
    def exactly_one_target(self) -> "CatalogItemMap":
        if (self.canonical_item_id is None) == (self.create_item is None):
            raise ValueError("choose canonical_item_id or create_item, but not both")
        if self.item_pack_id is not None and self.new_pack is not None:
            raise ValueError("choose item_pack_id or new_pack, but not both")
        if self.create_item is not None and (
            self.item_pack_id is not None or self.new_pack is not None
        ):
            raise ValueError("a created item takes its pack from create_item")
        return self
