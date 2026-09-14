"""Sentry initialization and event scrubbing."""

from collections.abc import MutableMapping
from copy import deepcopy
from importlib.metadata import PackageNotFoundError, version
from typing import cast

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration
from sentry_sdk.types import Event, Hint

from app.config import Settings
from app.logging import job_id_var, request_id_var, tenant_id_var


def _package_version() -> str:
    try:
        return version("apron-api")
    except PackageNotFoundError:
        return "0.1.0"


def _remove_email_keys(value: object) -> None:
    """Remove email fields from the structured portions of an event."""
    if isinstance(value, MutableMapping):
        mapping = cast("MutableMapping[object, object]", value)
        for name in list(mapping):
            if isinstance(name, str) and name.lower() == "email":
                del mapping[name]
            else:
                _remove_email_keys(mapping[name])
    elif isinstance(value, list):
        for item in value:
            _remove_email_keys(item)


def before_send(event: Event, hint: Hint) -> Event:
    del hint
    scrubbed = deepcopy(event)
    tags = scrubbed.get("tags")
    if not isinstance(tags, dict):
        tags = {}
        scrubbed["tags"] = tags
    for name, value in (
        ("request_id", request_id_var.get()),
        ("tenant_id", tenant_id_var.get()),
        ("job_id", job_id_var.get()),
    ):
        if value is not None:
            tags[name] = value

    request = scrubbed.get("request")
    if isinstance(request, dict):
        _remove_email_keys(request)
        headers = request.get("headers")
        if isinstance(headers, dict):
            for name in list(headers):
                if str(name).lower() in {"authorization", "cookie"}:
                    del headers[name]
        for name in list(request):
            if str(name).lower() in {"data", "body"}:
                del request[name]

    for name in ("extra", "user", "contexts"):
        _remove_email_keys(scrubbed.get(name))
    return scrubbed


def init_sentry(settings: Settings) -> None:
    dsn = getattr(settings, "SENTRY_DSN", getattr(settings, "sentry_dsn", None))
    if not dsn:
        return
    environment = getattr(settings, "ENV", getattr(settings, "env", "local"))
    sentry_sdk.init(
        dsn=str(dsn),
        environment=str(environment),
        release=_package_version(),
        traces_sample_rate=0.1,
        send_default_pii=False,
        integrations=[FastApiIntegration(), StarletteIntegration(), SqlalchemyIntegration()],
        before_send=before_send,
    )
