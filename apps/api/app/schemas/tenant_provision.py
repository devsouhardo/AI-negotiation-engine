"""Request and response for provisioning the API tenant of a new organization (#503)."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.settings import Region, TenantSettingsUpdate


class TenantProvisionRequest(BaseModel):
    """The organization's display name and its week-one decisions.

    Deliberately carries no tenant id, organization id or slug: the tenant is
    the verified JWT's organization and nothing in the body can name another.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    base_currency: str
    region: Region
    retention_days: int = Field(ge=30, le=2_147_483_647)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        """Refuse a name that is only whitespace."""

        stripped = value.strip()
        if not stripped:
            raise ValueError("name must not be blank")
        return stripped

    @field_validator("base_currency", mode="before")
    @classmethod
    def validate_currency(cls, value: object) -> object:
        """Same three-letter ISO shape the settings API enforces."""

        return TenantSettingsUpdate.validate_currency(value)

    def settings_patch(self) -> TenantSettingsUpdate:
        """The week-one choices as the settings patch they become."""

        return TenantSettingsUpdate(
            base_currency=self.base_currency,
            region=self.region,
            retention_days=self.retention_days,
        )


class TenantProvisionRead(BaseModel):
    """The provisioned tenant; ``created`` is false when an earlier call already made it."""

    tenant_id: UUID
    name: str
    slug: str
    created: bool
    base_currency: str
    region: Region
    retention_days: int


__all__ = ["TenantProvisionRead", "TenantProvisionRequest"]
