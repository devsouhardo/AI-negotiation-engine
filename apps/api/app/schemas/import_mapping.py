"""Typed request and response schemas for import mappings."""

import re
from datetime import datetime
from typing import ClassVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.import_mapping import TaxConvention, Template

_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")


class ImportMappingCreate(BaseModel):
    """Fields accepted when creating or replacing an import mapping."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    template: Template
    column_map: dict[str, str]
    tax_convention: TaxConvention
    currency_default: str | None = None
    site_default: UUID | None = None

    _CURRENCY_PATTERN: ClassVar[re.Pattern[str]] = _CURRENCY_PATTERN

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("currency_default", mode="before")
    @classmethod
    def normalize_currency_default(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        normalized = value.upper()
        if not cls._CURRENCY_PATTERN.fullmatch(normalized):
            raise ValueError("currency_default must contain exactly three letters")
        return normalized


class ImportMappingRead(BaseModel):
    """A persisted import mapping."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    name: str
    template: Template
    column_map: dict[str, str]
    tax_convention: TaxConvention
    currency_default: str | None
    site_default: UUID | None
    created_at: datetime
    updated_at: datetime


class MappingValidateRequest(BaseModel):
    """The candidate mapping checked by ``POST /import-mappings/validate``."""

    model_config = ConfigDict(extra="forbid")

    template: Template
    column_map: dict[str, str]
    tax_convention: TaxConvention
    currency_default: str | None = None
    site_default: UUID | None = None


class ColumnConflict(BaseModel):
    """One source column mapped to more than one value target."""

    model_config = ConfigDict(extra="forbid")

    column: str
    targets: list[str]


class MappingTarget(BaseModel):
    """One column target a template accepts, with its display label."""

    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    required: bool


class MappingValidation(BaseModel):
    """The result of checking a mapping against its template and tax rules."""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    missing_required: list[str]
    unknown_columns: list[str]
    conflicts: list[ColumnConflict]
    warnings: list[str]
    targets: list[MappingTarget]


__all__ = [
    "ColumnConflict",
    "ImportMappingCreate",
    "ImportMappingRead",
    "MappingTarget",
    "MappingValidateRequest",
    "MappingValidation",
]
