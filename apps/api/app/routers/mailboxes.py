"""Connect, configure and disconnect buyer mailboxes through Nylas."""

import secrets
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_role
from app.auth.principal import Principal, current_principal
from app.config import Settings, get_settings
from app.db.session import get_session
from app.db.tenant import tenant_session
from app.errors import Conflict, FeatureDisabled, NotFound, ValidationFailed
from app.integrations.nylas import NylasClient, NylasError
from app.models.mailbox import MailboxConnection, MailboxStatus
from app.schemas.mailbox import (
    ConnectRequest,
    ConnectResponse,
    FolderOut,
    MailboxOut,
    MailboxPatch,
    OAuthCallback,
)
from app.services.audit import audit, snapshot

router = APIRouter(prefix="/mailboxes", tags=["mailboxes"])

# Nylas redirects the buyer's browser here on the web app, which then forwards
# the code to POST /mailboxes/callback with the caller's own bearer token.
_CALLBACK_PATH = "/integrations/mailbox/callback"


def _redirect_uri(settings: Settings) -> str:
    return f"{settings.WEB_BASE_URL.rstrip('/')}{_CALLBACK_PATH}"


class MailboxList(BaseModel):
    """The tenant's mailboxes and whether this deployment syncs mailboxes at all (#797)."""

    model_config = ConfigDict(extra="forbid")

    # False when NYLAS_ENABLED is off or Nylas has no credentials here: connect would
    # answer feature_disabled, so the screens say sync is off before anyone clicks.
    sync_enabled: bool
    items: list[MailboxOut]


def _sync_enabled(settings: Settings) -> bool:
    return (
        settings.NYLAS_ENABLED
        and settings.NYLAS_CLIENT_ID is not None
        and settings.NYLAS_API_KEY is not None
    )


def nylas_client(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> NylasClient:
    """Build a Nylas client, or refuse the route when the flag is off."""

    if not settings.NYLAS_ENABLED:
        raise FeatureDisabled("Mailbox sync is not enabled in this environment")
    transport = getattr(request.app.state, "nylas_transport", None)
    try:
        return NylasClient.from_settings(settings, transport=transport, session=session)
    except NylasError as exc:
        raise FeatureDisabled(str(exc)) from exc


def _upstream_failure(exc: NylasError) -> Conflict:
    """Turn a Nylas failure into a problem the caller can act on."""

    return Conflict(
        str(exc),
        status=502,
        type="upstream_error",
        title="Mailbox provider request failed",
    )


async def _mailbox_or_404(session: AsyncSession, mailbox_id: UUID) -> MailboxConnection:
    mailbox = await session.scalar(
        select(MailboxConnection).where(MailboxConnection.id == mailbox_id)
    )
    if mailbox is None:
        raise NotFound(f"Mailbox connection {mailbox_id} was not found")
    return mailbox


@router.post("/connect", response_model=ConnectResponse)
async def connect(
    payload: ConnectRequest,
    _: Annotated[Principal, Depends(require_role("admin"))],
    client: Annotated[NylasClient, Depends(nylas_client)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ConnectResponse:
    """Return the Nylas hosted-auth URL that starts a mailbox connect."""

    redirect_uri = _redirect_uri(settings)
    state = secrets.token_urlsafe(32)
    return ConnectResponse(
        auth_url=client.hosted_auth_url(
            redirect_uri=redirect_uri,
            provider=payload.provider,
            state=state,
            login_hint=payload.login_hint,
        ),
        state=state,
        redirect_uri=redirect_uri,
    )


@router.post("/callback", response_model=MailboxOut, status_code=201)
async def callback(
    payload: OAuthCallback,
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    client: Annotated[NylasClient, Depends(nylas_client)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MailboxConnection:
    """Exchange a hosted-auth code and record the resulting mailbox connection."""

    try:
        grant = await client.exchange_code(code=payload.code, redirect_uri=_redirect_uri(settings))
    except NylasError as exc:
        raise _upstream_failure(exc) from exc

    existing = await session.scalar(
        select(MailboxConnection).where(MailboxConnection.grant_id == grant.grant_id)
    )
    if existing is not None:
        # Reconnecting the same mailbox reactivates the row and keeps its
        # folder choice, rather than creating a second connection to it.
        before = snapshot(existing)
        existing.status = MailboxStatus.CONNECTED.value
        existing.last_error = None
        existing.email_address = grant.email.strip().lower()
        await session.flush()
        await session.refresh(existing)
        await audit(
            session,
            action="mailbox.reconnect",
            entity_type="mailbox_connection",
            entity_id=existing.id,
            before=cast("dict[str, object]", before),
            after=cast("dict[str, object]", snapshot(existing)),
            actor=principal,
        )
        await session.flush()
        return existing

    mailbox = MailboxConnection.new(
        tenant_id=principal.tenant_id,
        provider=grant.provider.value,
        grant_id=grant.grant_id,
        email_address=grant.email,
    )
    session.add(mailbox)
    await session.flush()
    await session.refresh(mailbox)
    await audit(
        session,
        action="mailbox.connect",
        entity_type="mailbox_connection",
        entity_id=mailbox.id,
        after=cast("dict[str, object]", snapshot(mailbox)),
        actor=principal,
    )
    await session.flush()
    return mailbox


@router.get("", response_model=MailboxList)
async def list_mailboxes(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MailboxList:
    """List the tenant's mailbox connections, newest first, even when sync is disabled,
    and say whether this deployment syncs mailboxes."""

    rows = await session.scalars(
        select(MailboxConnection).order_by(MailboxConnection.created_at.desc())
    )
    return MailboxList(
        sync_enabled=_sync_enabled(settings),
        items=[MailboxOut.model_validate(row) for row in rows],
    )


@router.get("/{mailbox_id}/folders", response_model=list[FolderOut])
async def list_folders(
    mailbox_id: UUID,
    _: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    client: Annotated[NylasClient, Depends(nylas_client)],
) -> list[FolderOut]:
    """List the folders a buyer can choose on a connected mailbox."""

    mailbox = await _mailbox_or_404(session, mailbox_id)
    try:
        folders = await client.folders(mailbox.grant_id)
    except NylasError as exc:
        raise _upstream_failure(exc) from exc
    return [FolderOut(id=identifier, name=name) for identifier, name in folders]


@router.patch("/{mailbox_id}", response_model=MailboxOut)
async def set_folder(
    mailbox_id: UUID,
    payload: MailboxPatch,
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    client: Annotated[NylasClient, Depends(nylas_client)],
) -> MailboxConnection:
    """Point a connection at the folder APRON should read."""

    mailbox = await _mailbox_or_404(session, mailbox_id)
    try:
        folders = await client.folders(mailbox.grant_id)
    except NylasError as exc:
        raise _upstream_failure(exc) from exc
    names = {identifier: name for identifier, name in folders}
    if payload.folder_id not in names:
        raise ValidationFailed(f"folder_id {payload.folder_id} is not on this mailbox")

    before = snapshot(mailbox)
    mailbox.folder_id = payload.folder_id
    mailbox.folder_name = payload.folder_name or names[payload.folder_id]
    # A folder change restarts paging: the old cursor belongs to the old folder.
    mailbox.cursor = None
    await session.flush()
    await session.refresh(mailbox)
    await audit(
        session,
        action="mailbox.set_folder",
        entity_type="mailbox_connection",
        entity_id=mailbox.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(mailbox)),
        actor=principal,
    )
    await session.flush()
    return mailbox


@router.delete("/{mailbox_id}", status_code=204)
async def disconnect(
    mailbox_id: UUID,
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    client: Annotated[NylasClient, Depends(nylas_client)],
) -> None:
    """Revoke the grant at Nylas and mark the connection revoked."""

    mailbox = await _mailbox_or_404(session, mailbox_id)
    before = snapshot(mailbox)
    try:
        await client.revoke(mailbox.grant_id)
    except NylasError as exc:
        # A grant Nylas has already dropped is still a successful disconnect.
        if exc.status != 404:  # noqa: PLR2004
            raise _upstream_failure(exc) from exc
    mailbox.status = MailboxStatus.REVOKED.value
    mailbox.cursor = None
    await session.flush()
    await session.refresh(mailbox)
    await audit(
        session,
        action="mailbox.disconnect",
        entity_type="mailbox_connection",
        entity_id=mailbox.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(mailbox)),
        actor=principal,
    )
    await session.flush()


__all__ = ["router"]
