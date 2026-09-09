import logging
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
import sentry_sdk
from app.config import Settings
from app.logging import (
    bind_request_id,
    clear_context,
    configure_logging,
    get_logger,
)
from app.observability.sentry import before_send, init_sentry
from structlog.testing import capture_logs

if TYPE_CHECKING:
    from sentry_sdk.types import Event


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "ENV": "staging",
        "LOG_LEVEL": "INFO",
        "SENTRY_DSN": None,
    }
    values.update(overrides)
    return cast("Settings", SimpleNamespace(**values))


def test_json_lines_contain_bound_fields() -> None:
    configure_logging(_settings())
    clear_context()
    bind_request_id("r1")
    from app.logging import bind_tenant  # noqa: PLC0415

    bind_tenant("t1")

    with capture_logs() as events:
        get_logger().info("test event")

    assert events[-1]["request_id"] == "r1"
    assert events[-1]["tenant_id"] == "t1"
    clear_context()


def test_clear_context_removes_fields() -> None:
    configure_logging(_settings())
    clear_context()
    bind_request_id("r1")
    clear_context()

    with capture_logs() as events:
        get_logger().info("test event")

    assert "request_id" not in events[-1]


def test_stdlib_logger_routes_through_structlog(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(_settings())
    clear_context()
    bind_request_id("r1")

    logging.getLogger("uvicorn.error").warning("x")

    captured = capsys.readouterr()
    assert "request_id" in (captured.out + captured.err)
    clear_context()


def test_sentry_before_send_strips_auth_header_and_tags_request_id() -> None:
    configure_logging(_settings())
    clear_context()
    bind_request_id("r1")
    event: dict[str, object] = {
        "request": {"headers": {"Authorization": "secret", "Cookie": "private"}}
    }

    result = before_send(cast("Event", event), {})

    assert result is not None
    request = result["request"]
    assert isinstance(request, dict)
    headers = request["headers"]
    assert isinstance(headers, dict)
    assert "Authorization" not in headers
    assert "Cookie" not in headers
    tags = result["tags"]
    assert isinstance(tags, dict)
    assert tags["request_id"] == "r1"
    clear_context()


def test_sentry_not_initialized_without_dsn() -> None:
    init_sentry(_settings(SENTRY_DSN=None))

    assert sentry_sdk.is_initialized() is False
