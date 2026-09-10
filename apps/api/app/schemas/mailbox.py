"""Typed mailbox-connection API schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.integrations.nylas import MailboxProvider

__all__ = [
    "ConnectRequest",
    "ConnectResponse",
    "FolderOut",
    "MailboxOut",
    "MailboxPatch",
    "OAuthCallback",
]


class ConnectRequest(BaseModel):
    """Fields accepted when starting a mailbox connect."""

    model_config = ConfigDict(extra="forbid")

    provider: MailboxProvider
    login_hint: str | None = None


class ConnectResponse(BaseModel):
    """Where to send the buyer, and the state to echo back on the callback."""

    auth_url: str
    state: str
    redirect_uri: str


class OAuthCallback(BaseModel):
    """The hosted-auth code the web app forwards after Nylas redirects back.

    The tenant is never read from this payload. It comes from the caller's JWT,
    so a code obtained elsewhere cannot attach a mailbox to another tenant.
    """

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1)
    state: str | None = None


class MailboxPatch(BaseModel):
    """The folder a buyer chose to have APRON read."""

    model_config = ConfigDict(extra="forbid")

    folder_id: str = Field(min_length=1)
    folder_name: str | None = None


class FolderOut(BaseModel):
    """One folder or label available on a connected mailbox."""

    id: str
    name: str


class MailboxOut(BaseModel):
    """A connected mailbox as the API returns it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    provider: str
    email_address: str
    folder_id: str | None
    folder_name: str | None
    status: str
    last_synced_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime
