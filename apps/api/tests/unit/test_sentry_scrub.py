from typing import TYPE_CHECKING, cast

from app.logging import bind_request_id, clear_context
from app.observability.sentry import before_send

if TYPE_CHECKING:
    from sentry_sdk.types import Event


def test_before_send_removes_pii_fields() -> None:
    clear_context()
    bind_request_id("request-123")
    event: dict[str, object] = {
        "request": {
            "headers": {
                "authorization": "Bearer secret-token",
                "cookie": "session=private",
            },
            "data": {"email": "buyer@example.com", "message": "private body"},
        },
        "extra": {"email": "extra@example.com"},
        "user": {"email": "user@example.com"},
    }

    result = before_send(cast("Event", event), {})

    request = result["request"]
    assert isinstance(request, dict)
    headers = request["headers"]
    assert isinstance(headers, dict)
    assert "authorization" not in headers
    assert "cookie" not in headers
    assert "data" not in request
    assert "email" not in result["extra"]
    assert "email" not in result["user"]
    assert result["tags"]["request_id"] == "request-123"
    clear_context()
