"""Typed request and response schemas for tenant settings."""

from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Self, cast
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.models.tenant_settings import DEFAULT_SCORE_WEIGHTS, DEFAULT_WON_DEFINITION
from app.rules.currency import ISO_4217

RETENTION_MIN_DAYS = 30
RETENTION_MAX_DAYS = 36_500
WON_DEFINITION_MAX_LENGTH = 2_000


class Region(StrEnum):
    """Supported processing regions."""

    US = "us"
    EU = "eu"


class TaxDefault(StrEnum):
    """How supplier prices treat tax by default."""

    EXCLUSIVE = "exclusive"
    INCLUSIVE = "inclusive"
    UNKNOWN = "unknown"


class ChecklistItem(StrEnum):
    """The ten onboarding decisions tracked by setup."""

    NDA_DPA_SIGNED = "nda_dpa_signed"
    SAMPLE_RECEIVED = "sample_received"
    REGION_RETENTION_DECIDED = "region_retention_decided"
    MAILBOX_CONNECTED = "mailbox_connected"
    NETSUITE_SANDBOX = "netsuite_sandbox"
    ITEM_MASTER_IMPORTED = "item_master_imported"
    CONTRACTS_UPLOADED = "contracts_uploaded"
    DO_NOT_CITE_REVIEWED = "do_not_cite_reviewed"
    POLICY_LIMITS_SET = "policy_limits_set"
    SUBPROCESSOR_LIST_SENT = "subprocessor_list_sent"


class ChecklistStatus(StrEnum):
    """The two states of an onboarding checklist item."""

    DONE = "done"
    PENDING = "pending"


def default_checklist() -> dict[ChecklistItem, ChecklistStatus]:
    """Return all checklist items in their initial pending state."""

    return {item: ChecklistStatus.PENDING for item in ChecklistItem}


def _complete_checklist(value: object) -> dict[object, object]:
    if not isinstance(value, Mapping):
        raise ValueError("checklist must be an object")
    complete: dict[object, object] = {item: ChecklistStatus.PENDING for item in ChecklistItem}
    known = {item.value for item in ChecklistItem}
    # Rows written before an item was renamed still carry the old key. Dropping
    # unknown keys here keeps a stored row readable instead of failing
    # validation, which is what a data migration would otherwise be for.
    stored = cast("Mapping[object, object]", value)
    complete.update({k: v for k, v in stored.items() if str(k) in known})
    return complete


class ScoreWeights(BaseModel):
    """Tenant-visible supplier score weights; rules/supplier_score.py renormalises them."""

    model_config = ConfigDict(extra="forbid")

    price: int = Field(ge=0)
    accuracy: int = Field(ge=0)
    responsiveness: int = Field(ge=0)
    compliance: int = Field(ge=0)
    # Score v2 (#267) components: optional so a v1-shaped body stays valid.
    reliability: int = Field(default=DEFAULT_SCORE_WEIGHTS["reliability"], ge=0)
    quote_discipline: int = Field(default=DEFAULT_SCORE_WEIGHTS["quote_discipline"], ge=0)

    @model_validator(mode="after")
    def reject_all_zero(self) -> Self:
        """A total of zero has no meaningful renormalisation."""

        total = (
            self.price
            + self.accuracy
            + self.responsiveness
            + self.compliance
            + self.reliability
            + self.quote_discipline
        )
        if total == 0:
            raise ValueError("score_weights must not all be zero")
        return self


class TenantSettingsRead(BaseModel):
    """Settings returned by the API, including derived lock and full checklist."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    base_currency: str
    region: Region
    timezone: str
    region_locked_at: datetime | None
    retention_days: int
    tax_default: TaxDefault
    digest_enabled: bool
    autonomy_level: int
    won_definition: str = DEFAULT_WON_DEFINITION
    single_site: bool
    compare_across_sites: bool = False
    checklist: dict[ChecklistItem, ChecklistStatus]
    score_weights: dict[str, int] = DEFAULT_SCORE_WEIGHTS
    ingest_key: str | None = None
    ingest_address: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("checklist", mode="before")
    @classmethod
    def fill_checklist(cls, value: object) -> dict[object, object]:
        """Render omitted stored items as pending without changing the row."""

        return _complete_checklist(value)

    region_locked: bool = False

    @model_validator(mode="after")
    def derive_region_locked(self) -> Self:
        """Derive the response flag from the persisted lock timestamp."""

        self.region_locked = self.region_locked_at is not None
        return self


class TenantSettingsUpdate(BaseModel):
    """Optional admin patch for tenant settings."""

    model_config = ConfigDict(extra="forbid")

    base_currency: str | None = None
    region: Region | None = None
    timezone: str | None = None
    retention_days: int | None = None
    tax_default: TaxDefault | None = None
    digest_enabled: bool | None = None
    autonomy_level: int | None = Field(default=None, ge=0, le=3)
    won_definition: str | None = None
    single_site: bool | None = None
    compare_across_sites: bool | None = None
    checklist: dict[ChecklistItem, ChecklistStatus] | None = None
    score_weights: ScoreWeights | None = None

    @field_validator("retention_days", mode="before")
    @classmethod
    def validate_retention(cls, value: object) -> object:
        """Refuse out-of-range retention with a field message, not a raw bound (#651)."""

        if value is None:
            return value
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not RETENTION_MIN_DAYS <= value <= RETENTION_MAX_DAYS
        ):
            raise PydanticCustomError(
                "retention_range",
                "Retention must be a whole number between {low} and {high} days.",
                {"low": RETENTION_MIN_DAYS, "high": RETENTION_MAX_DAYS},
            )
        return value

    @field_validator("won_definition", mode="before")
    @classmethod
    def validate_won_definition(cls, value: object) -> object:
        """Strip and bound the won definition to 1-2,000 characters (#651)."""

        if not isinstance(value, str):
            return value
        stripped = value.strip()
        if not 1 <= len(stripped) <= WON_DEFINITION_MAX_LENGTH:
            raise PydanticCustomError(
                "won_definition_length",
                "Won definition must be 1 to {high} characters.",
                {"high": WON_DEFINITION_MAX_LENGTH},
            )
        return stripped

    @field_validator("base_currency", mode="before")
    @classmethod
    def validate_currency(cls, value: object) -> object:
        """Normalise the code and refuse anything that is not ISO 4217 (#646)."""

        if not isinstance(value, str):
            return value
        normalized = value.upper()
        if normalized not in ISO_4217:
            raise ValueError("base_currency must be a valid ISO 4217 three-letter code")
        return normalized

    @field_validator("timezone", mode="before")
    @classmethod
    def validate_timezone(cls, value: object) -> object:
        """Reject a timezone name that ``zoneinfo`` cannot resolve."""

        if not isinstance(value, str):
            return value
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("timezone must be a valid IANA zone name") from error
        return value


class TenantDisplaySettings(BaseModel):
    """The handful of tenant settings every role may read to format a screen."""

    timezone: str
    base_currency: str


__all__ = [
    "ChecklistItem",
    "ChecklistStatus",
    "Region",
    "ScoreWeights",
    "TaxDefault",
    "TenantDisplaySettings",
    "TenantSettingsRead",
    "TenantSettingsUpdate",
    "default_checklist",
]
