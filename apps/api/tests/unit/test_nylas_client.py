"""Nylas v3 client tests against recorded responses."""

import base64
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from app.integrations.nylas import MailboxProvider, NylasClient, NylasError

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


async def test_messages_page_token_replaces_the_filter_query() -> None:
    seen: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"data": [{"id": "m1", "date": 1_760_000_000}]})

    client = _client(handler)
    await client.messages(GRANT, folder_id="INBOX", limit=10)
    await client.messages(GRANT, folder_id="INBOX", cursor="page-2", limit=10)

    assert seen[0] == {"in": "INBOX", "limit": "10"}
    # Nylas carries the original query on the token, so resending "in" here
    # would be ignored at best and widen the window at worst.
    assert seen[1] == {"page_token": "page-2"}


async def test_message_without_id_is_skipped() -> None:
    handler = lambda request: httpx.Response(  # noqa: E731
        200,
        json={"data": [{"subject": "no id"}, {"id": "m2"}], "next_cursor": ""},
    )

    page = await _client(handler).messages(GRANT, folder_id="INBOX")

    assert [message.id for message in page.messages] == ["m2"]
    assert page.next_cursor is None


async def test_http_error_raises_nylas_error_with_status() -> None:
    handler = lambda request: httpx.Response(401, text="invalid api key")  # noqa: E731

    with pytest.raises(NylasError) as caught:
        await _client(handler).folders(GRANT)

    assert caught.value.status == 401
    assert caught.value.retryable is False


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
