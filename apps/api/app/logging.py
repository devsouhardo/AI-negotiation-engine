"""Structured logging and request context helpers."""

import logging as stdlib_logging
import os
from contextvars import ContextVar
from typing import Final, cast

import structlog
from structlog.stdlib import ProcessorFormatter

from app.config import Settings

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
tenant_id_var: ContextVar[str | None] = ContextVar("tenant_id", default=None)
user_id_var: ContextVar[str | None] = ContextVar("user_id", default=None)
job_id_var: ContextVar[str | None] = ContextVar("job_id", default=None)

_STRUCTLOG_HANDLER_MARKER: Final[str] = "_apron_structlog_handler"


def bind_request_id(value: str) -> None:
    request_id_var.set(value)
    structlog.contextvars.bind_contextvars(request_id=value)


def bind_tenant(value: str) -> None:
    tenant_id_var.set(value)
    structlog.contextvars.bind_contextvars(tenant_id=value)


def bind_user(value: str) -> None:
    user_id_var.set(value)
    structlog.contextvars.bind_contextvars(user_id=value)


def bind_job(value: str) -> None:
    job_id_var.set(value)
    structlog.contextvars.bind_contextvars(job_id=value)


def clear_context() -> None:
    """Clear both exported context variables and structlog's context."""

    request_id_var.set(None)
    tenant_id_var.set(None)
    user_id_var.set(None)
    job_id_var.set(None)
    structlog.contextvars.clear_contextvars()


def get_logger() -> structlog.stdlib.BoundLogger:
    bound_fields = {
        name: value
        for name, value in (
            ("request_id", request_id_var.get()),
            ("tenant_id", tenant_id_var.get()),
            ("user_id", user_id_var.get()),
            ("job_id", job_id_var.get()),
        )
        if value is not None
    }
    return cast("structlog.stdlib.BoundLogger", structlog.get_logger().bind(**bound_fields))


def _setting(settings: Settings, name: str, default: object) -> object:
    value = getattr(settings, name, default)
    if value is not default:
        return value
    return getattr(settings, name.lower(), default)


def _log_level(settings: Settings) -> int:
    configured = _setting(settings, "LOG_LEVEL", "INFO")
    level_name = str(configured).upper()
    level = getattr(stdlib_logging, level_name, stdlib_logging.INFO)
    return level if isinstance(level, int) else stdlib_logging.INFO


def configure_logging(settings: Settings) -> None:
    """Configure structlog and route standard-library logs through it."""

    level = _log_level(settings)
    environment = str(_setting(settings, "ENV", "local"))
    log_format = str(_setting(settings, "LOG_FORMAT", os.getenv("LOG_FORMAT", "")))
    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer()
        if environment != "local" or log_format.lower() == "json"
        else structlog.dev.ConsoleRenderer()
    )
    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    structlog.configure(
        processors=[*shared_processors, ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=False,
    )

    formatter = ProcessorFormatter(
        processor=renderer,
        foreign_pre_chain=shared_processors,
    )
    root_logger = stdlib_logging.getLogger()
    for handler in list(root_logger.handlers):
        if getattr(handler, _STRUCTLOG_HANDLER_MARKER, False):
            root_logger.removeHandler(handler)
    handler = stdlib_logging.StreamHandler()
    setattr(handler, _STRUCTLOG_HANDLER_MARKER, True)
    handler.setFormatter(formatter)
    root_logger.addHandler(handler)
    root_logger.setLevel(level)

    for name in ("uvicorn", "uvicorn.error", "alembic"):
        logger = stdlib_logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
        logger.setLevel(level)

    access_logger = stdlib_logging.getLogger("uvicorn.access")
    access_logger.handlers.clear()
    access_logger.propagate = True
    access_logger.setLevel(stdlib_logging.WARNING)

    sqlalchemy_logger = stdlib_logging.getLogger("sqlalchemy.engine")
    sqlalchemy_logger.handlers.clear()
    sqlalchemy_logger.propagate = True
    sqlalchemy_logger.setLevel(
        stdlib_logging.DEBUG if level == stdlib_logging.DEBUG else stdlib_logging.WARNING
    )
