"""Typed client for the Nylas v3 API.

APRON reads buyer mailboxes through Nylas rather than talking to Gmail and
Microsoft Graph directly. On Nylas's Shared Google App the OAuth client, its
Google verification and its annual CASA assessment belong to Nylas, so APRON
holds no Google credentials at all: a connected mailbox is a Nylas ``grant_id``
plus the folder the buyer picked, and every later call authenticates with the
Nylas API key.

Everything a supplier put in a mailbox is untrusted input. This module only
moves bytes: it parses Nylas's own envelope into typed values and hands raw
RFC 2822 on untouched. It never interprets message content.
"""

import base64
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Self
from urllib.parse import urlencode

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.integrations.retry import DEFAULT_ATTEMPTS, retry_async

__all__ = [
    "MailboxProvider",
    "NylasClient",
    "NylasError",
    "NylasGrant",
    "NylasMessage",
    "NylasMessagePage",
]

_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
_MESSAGE_PAGE_LIMIT = 50
# The only Google scope APRON ever asks for. Sent on every connect so the grant
# never inherits broader defaults configured on the Nylas connector.
_GOOGLE_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


class MailboxProvider(StrEnum):
    """A mailbox backend Nylas can connect, as Nylas names it."""

    GOOGLE = "google"
    MICROSOFT = "microsoft"
    IMAP = "imap"


class NylasError(RuntimeError):
    """A Nylas request failed. ``status`` is the HTTP status, 0 for transport errors."""

    def __init__(self, message: str, *, status: int = 0, request_id: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.request_id = request_id

    @property
    def retryable(self) -> bool:
        """Whether retrying the same call could plausibly succeed."""

        return self.status in {0, 429} or self.status >= 500  # noqa: PLR2004


@dataclass(frozen=True, slots=True)
class NylasGrant:
    """A connected mailbox, as returned by the hosted-auth code exchange."""

    grant_id: str
    email: str
    provider: MailboxProvider

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> Self:
        """Read a grant out of a ``/v3/connect/token`` response."""

        grant_id = payload.get("grant_id")
        email = payload.get("email")
        if not isinstance(grant_id, str) or not grant_id:
            raise NylasError("Nylas token response carried no grant_id")
        if not isinstance(email, str) or not email:
            raise NylasError("Nylas token response carried no email")
        raw_provider = payload.get("provider")
        try:
            provider = MailboxProvider(str(raw_provider))
        except ValueError as exc:
            raise NylasError(f"Nylas returned an unsupported provider: {raw_provider!r}") from exc
        return cls(grant_id=grant_id, email=email, provider=provider)


@dataclass(frozen=True, slots=True)
class NylasMessage:
    """One message header record. The body is fetched separately as raw MIME."""

    id: str
    subject: str | None
    date: datetime | None


@dataclass(frozen=True, slots=True)
class NylasMessagePage:
    """One page of message records and the cursor that continues after it."""

    messages: tuple[NylasMessage, ...]
    next_cursor: str | None


def _message(payload: dict[str, Any]) -> NylasMessage | None:
    """Read one message record, skipping anything without a usable id."""

    identifier = payload.get("id")
    if not isinstance(identifier, str) or not identifier:
        return None
    subject = payload.get("subject")
    raw_date = payload.get("date")
    # Nylas dates are epoch seconds; a missing or malformed one is not fatal
    # because the cursor, not the date, is what drives incremental sync.
    date = (
        datetime.fromtimestamp(raw_date, tz=UTC)
        if isinstance(raw_date, int) and not isinstance(raw_date, bool)
        else None
    )
    return NylasMessage(
        id=identifier,
        subject=subject if isinstance(subject, str) else None,
        date=date,
    )


class NylasClient:
    """Async Nylas v3 client scoped to one APRON deployment's Nylas application."""

    def __init__(  # noqa: PLR0913 -- constructor exposes each client seam
        self,
        *,
        api_uri: str,
        client_id: str,
        api_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
        session: AsyncSession | None = None,
        retry_attempts: int = DEFAULT_ATTEMPTS,
    ) -> None:
        self._api_uri = api_uri.rstrip("/")
        self._client_id = client_id
        self._api_key = api_key
        self._transport = transport
        self._session = session
        self._retry_attempts = retry_attempts

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        session: AsyncSession | None = None,
    ) -> Self:
        """Build a client, raising when the deployment is not configured for Nylas."""

        if settings.NYLAS_CLIENT_ID is None or settings.NYLAS_API_KEY is None:
            raise NylasError("NYLAS_CLIENT_ID and NYLAS_API_KEY are not configured")
        return cls(
            api_uri=settings.NYLAS_API_URI,
            client_id=settings.NYLAS_CLIENT_ID,
            api_key=settings.NYLAS_API_KEY.get_secret_value(),
            transport=transport,
            session=session,
        )

    def hosted_auth_url(
        self,
        *,
        redirect_uri: str,
        provider: MailboxProvider,
        state: str,
        login_hint: str | None = None,
    ) -> str:
        """Build the URL that sends a buyer to Nylas hosted auth.

        ``state`` is opaque to Nylas and comes back on the callback; the caller
        uses it to tie the callback to the tenant that started the connect.
        """

        query: dict[str, str] = {
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "provider": provider.value,
            "access_type": "offline",
            "state": state,
        }
        if provider is MailboxProvider.GOOGLE:
            query["scope"] = _GOOGLE_SCOPE
        if login_hint is not None:
            query["login_hint"] = login_hint
        return f"{self._api_uri}/v3/connect/auth?{urlencode(query)}"

    async def exchange_code(self, *, code: str, redirect_uri: str) -> NylasGrant:
        """Trade a hosted-auth code for a durable grant on the connected mailbox."""

        payload = await self._request(
            "POST",
            "/v3/connect/token",
            json={
                "client_id": self._client_id,
                "client_secret": self._api_key,
                "code": code,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            authenticated=False,
        )
        return NylasGrant.from_payload(payload)

    async def folders(self, grant_id: str) -> tuple[tuple[str, str], ...]:
        """Return ``(id, name)`` for every folder or label on the grant."""

        payload = await self._request("GET", f"/v3/grants/{grant_id}/folders")
        data = payload.get("data")
        if not isinstance(data, list):
            return ()
        folders: list[tuple[str, str]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            identifier = item.get("id")
            name = item.get("name")
            if isinstance(identifier, str) and isinstance(name, str):
                folders.append((identifier, name))
        return tuple(folders)

    async def messages(
        self,
        grant_id: str,
        *,
        folder_id: str,
        cursor: str | None = None,
        received_after: datetime | None = None,
        limit: int = _MESSAGE_PAGE_LIMIT,
    ) -> NylasMessagePage:
        """List one page of messages in ``folder_id``, newest first.

        A ``cursor`` continues a previous page and carries the original query
        with it, so Nylas ignores every other filter when one is supplied.
        Passing both would silently widen the window on the second page.
        """

        if cursor is not None:
            query = {"page_token": cursor}
        else:
            query = {"in": folder_id, "limit": str(limit)}
            if received_after is not None:
                query["received_after"] = str(int(received_after.timestamp()))
        payload = await self._request("GET", f"/v3/grants/{grant_id}/messages", params=query)
        data = payload.get("data")
        records = data if isinstance(data, list) else []
        messages = tuple(
            message
            for message in (_message(item) for item in records if isinstance(item, dict))
            if message is not None
        )
        next_cursor = payload.get("next_cursor")
        return NylasMessagePage(
            messages=messages,
            next_cursor=next_cursor if isinstance(next_cursor, str) and next_cursor else None,
        )

    async def raw_mime(self, grant_id: str, message_id: str) -> bytes:
        """Return the original RFC 2822 bytes of one message, untouched."""

        payload = await self._request(
            "GET",
            f"/v3/grants/{grant_id}/messages/{message_id}",
            params={"fields": "raw_mime"},
        )
        data = payload.get("data")
        encoded = data.get("raw_mime") if isinstance(data, dict) else None
        if not isinstance(encoded, str) or not encoded:
            raise NylasError(f"Nylas returned no raw_mime for message {message_id}")
        return _decode_raw_mime(encoded, message_id)

    async def revoke(self, grant_id: str) -> None:
        """Delete the grant, which is what disconnecting a mailbox means to Nylas."""

        await self._request("DELETE", f"/v3/grants/{grant_id}")

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        authenticated: bool = True,
    ) -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        if authenticated:
            headers["Authorization"] = f"Bearer {self._api_key}"

        async def _attempt() -> dict[str, Any]:
            async with httpx.AsyncClient(
                base_url=self._api_uri,
                timeout=_TIMEOUT,
                transport=self._transport,
            ) as client:
                try:
                    response = await client.request(
                        method, path, params=params, json=json, headers=headers
                    )
                except httpx.HTTPError as exc:
                    raise NylasError(f"Nylas request to {path} failed: {exc}") from exc
            return _payload(response, path)

        return await retry_async(
            _attempt,
            attempts=self._retry_attempts,
            retry_on=lambda exc: isinstance(exc, NylasError) and exc.retryable,
            session=self._session,
            service=f"nylas.{path.strip('/').split('/')[-1]}",
        )


def _decode_raw_mime(encoded: str, message_id: str) -> bytes:
    """Decode Nylas's base64url raw MIME, tolerating stripped padding."""

    padded = encoded + "=" * (-len(encoded) % 4)
    try:
        return base64.urlsafe_b64decode(padded)
    except (ValueError, TypeError) as exc:
        raise NylasError(f"Nylas returned undecodable raw_mime for message {message_id}") from exc


def _payload(response: httpx.Response, path: str) -> dict[str, Any]:
    """Turn a Nylas response into a payload dict or a typed error."""

    request_id = response.headers.get("x-request-id")
    if response.status_code >= 400:  # noqa: PLR2004
        raise NylasError(
            f"Nylas request to {path} returned {response.status_code}: {response.text[:512]}",
            status=response.status_code,
            request_id=request_id,
        )
    if response.status_code == 204 or not response.content:  # noqa: PLR2004
        return {}
    try:
        payload = response.json()
    except ValueError as exc:
        raise NylasError(
            f"Nylas request to {path} returned a non-JSON body",
            status=response.status_code,
            request_id=request_id,
        ) from exc
    if not isinstance(payload, dict):
        raise NylasError(
            f"Nylas request to {path} returned {type(payload).__name__}, expected an object",
            status=response.status_code,
            request_id=request_id,
        )
    return payload
