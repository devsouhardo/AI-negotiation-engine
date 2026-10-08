"""Typed site request and response schemas."""

import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.base import NulFreeModel


class SiteCreate(NulFreeModel):
    """Fields accepted when creating a site."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    country: str = Field(min_length=2, max_length=2)
    is_default: bool = False
    address: dict[str, object] | None = None

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("country", mode="before")
    @classmethod
    def normalize_country(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.upper()
            if not re.fullmatch(r"[A-Z]{2}", normalized):
                raise ValueError("country must contain exactly two letters")
            return normalized
        return value


class SitePatch(NulFreeModel):
    """Fields that may be changed after a site is created."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    is_default: bool | None = None
    address: dict[str, object] | None = None

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("country", mode="before")
    @classmethod
    def normalize_country(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.upper()
            if not re.fullmatch(r"[A-Z]{2}", normalized):
                raise ValueError("country must contain exactly two letters")
            return normalized
        return value


class SiteOut(BaseModel):
    """A persisted tenant site."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    name: str
    country: str
    is_default: bool
    address: dict[str, object] | None
    created_at: datetime
    updated_at: datetime


__all__ = ["SiteCreate", "SiteOut", "SitePatch"]
