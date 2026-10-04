"""Nylas v3 client tests against recorded responses."""

import base64
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from app.integrations import nylas as nylas_module
from app.integrations.nylas import MailboxProvider, NylasClient, NylasError
from app.integrations.retry import retry_async

API_URI = "https://api.us.nylas.com"
GRANT = "grant-1"


def _client(handler: object) -> NylasClient:
    return NylasClient(
        api_uri=API_URI,
        client_id="client-1",
        api_key="nyk_secret",
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
    )


def test_hosted_auth_url_carries_client_id_provider_state_and_readonly_scope() -> None:
    url = _client(lambda request: httpx.Response(200)).hosted_auth_url(
        redirect_uri="https://apron.tuiber.com/integrations/mailbox/callback",
        provider=MailboxProvider.GOOGLE,
        state="state-token",
    )

    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    assert parsed.path == "/v3/connect/auth"
    assert query["client_id"] == ["client-1"]
    assert query["provider"] == ["google"]
    assert query["state"] == ["state-token"]
    assert query["access_type"] == ["offline"]
    # Requested per connect, so a connector configured with broader defaults
    # (gmail.modify, calendar) never widens what APRON can do with a mailbox.
    assert query["scope"] == ["https://www.googleapis.com/auth/gmail.readonly"]


async def test_exchange_code_returns_grant() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        # The API key is the client_secret on this call and must not also be
        # sent as a bearer token, which Nylas rejects on /connect/token.
        seen["authorization"] = request.headers.get("authorization")
        return httpx.Response(
            200,
            json={
                "grant_id": GRANT,
                "email": "buyer@harborfresh.test",
                "provider": "google",
            },
        )

    grant = await _client(handler).exchange_code(code="code-1", redirect_uri="https://x.test/cb")

    assert seen["path"] == "/v3/connect/token"
    assert seen["authorization"] is None
    assert grant.grant_id == GRANT
    assert grant.provider is MailboxProvider.GOOGLE


async def test_exchange_code_without_grant_id_raises() -> None:
    handler = lambda request: httpx.Response(200, json={"email": "a@b.test"})  # noqa: E731

    with pytest.raises(NylasError, match="no grant_id"):
        await _client(handler).exchange_code(code="c", redirect_uri="https://x.test/cb")


async def test_raw_mime_decodes_base64url_without_padding() -> None:
    raw = b"From: supplier@example.test\r\nSubject: Quote\r\n\r\n120 cases at 4.50"
    encoded = base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["fields"] == "raw_mime"
        return httpx.Response(200, json={"data": {"raw_mime": encoded}})

    assert await _client(handler).raw_mime(GRANT, "message-1") == raw


async def test_later_pages_resend_folder_filter() -> None:
    seen: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"data": [{"id": "m1", "date": 1_760_000_000}]})

    after = datetime(2026, 9, 1, 12, 0, tzinfo=UTC)
    client = _client(handler)
    await client.messages(GRANT, folder_id="INBOX", received_after=after, limit=10)
    await client.messages(GRANT, folder_id="INBOX", cursor="page-2", received_after=after, limit=10)

    query = {"in": "INBOX", "limit": "10", "received_after": str(int(after.timestamp()))}
    assert seen[0] == query
    # Nylas and its own SDKs resend the whole query with the token; a page
    # without "in" would list the entire mailbox, not the chosen folder.
    assert seen[1] == {**query, "page_token": "page-2"}


async def test_folders_follow_next_cursor() -> None:
    pages = {
        None: {"data": [{"id": "INBOX", "name": "Inbox"}], "next_cursor": "folders-2"},
        "folders-2": {"data": [{"id": "Label_9", "name": "Supplier quotes"}]},
    }
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        token = request.url.params.get("page_token")
        seen.append(token)
        return httpx.Response(200, json=pages[token])

    folders = await _client(handler).folders(GRANT)

    assert folders == (("INBOX", "Inbox"), ("Label_9", "Supplier quotes"))
    assert seen == [None, "folders-2"]


async def test_errors_do_not_contain_grant_id(monkeypatch: pytest.MonkeyPatch) -> None:
    services: list[str] = []

    async def recording_retry(fn: Callable[[], Awaitable[object]], **kwargs: Any) -> object:
        services.append(kwargs["service"])
        return await retry_async(fn, **kwargs)

    monkeypatch.setattr(nylas_module, "retry_async", recording_retry)

    def handler(request: httpx.Request) -> httpx.Response:
        # A provider body that echoes the grant must not carry it out either.
        return httpx.Response(
            404,
            json={
                "request_id": "req-404",
                "error": {"type": "not_found_error", "message": f"grant {GRANT} not found"},
            },
        )

    client = _client(handler)
    calls = [
        client.folders(GRANT),
        client.messages(GRANT, folder_id="INBOX"),
        client.raw_mime(GRANT, "message-1"),
        client.revoke(GRANT),
    ]
    for call in calls:
        with pytest.raises(NylasError) as caught:
            await call
        assert GRANT not in str(caught.value)
        assert caught.value.request_id == "req-404"

    # The audit label names the operation, never a grant or message id.
    assert services == ["nylas.folders", "nylas.messages", "nylas.raw_mime", "nylas.revoke"]


async def test_message_without_id_is_skipped() -> None:
    handler = lambda request: httpx.Response(  # noqa: E731
        200,
        json={"data": [{"subject": "no id"}, {"id": "m2"}], "next_cursor": ""},
    )

    page = await _client(handler).messages(GRANT, folder_id="INBOX")

    assert [message.id for message in page.messages] == ["m2"]
    assert page.next_cursor is None


async def test_http_error_raises_nylas_error_with_status() -> None:
    handler = lambda request: httpx.Response(  # noqa: E731
        401, text="invalid api key", headers={"x-unique-id": "unique-401"}
    )

    with pytest.raises(NylasError) as caught:
        await _client(handler).folders(GRANT)

    assert caught.value.status == 401
    assert caught.value.retryable is False
    # Without a JSON body, Nylas's x-unique-id header is the request id.
    assert caught.value.request_id == "unique-401"


@pytest.mark.parametrize(
    ("status", "retryable"),
    [(0, True), (429, True), (500, True), (503, True), (400, False), (404, False)],
)
def test_retryable_classification(status: int, retryable: bool) -> None:
    assert NylasError("boom", status=status).retryable is retryable


async def test_transport_failure_is_a_nylas_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to host", request=request)

    with pytest.raises(NylasError) as caught:
        await _client(handler).folders(GRANT)

    assert caught.value.status == 0
    assert caught.value.retryable is True
