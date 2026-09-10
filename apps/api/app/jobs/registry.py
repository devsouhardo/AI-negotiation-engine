"""Job handler registration: maps a job's ``name`` to the coroutine that runs it."""

from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

Handler = Callable[[AsyncSession, dict[str, object]], Awaitable[None]]

_handlers: dict[str, Handler] = {}


def job(name: str) -> Callable[[Handler], Handler]:
    """Decorator: register ``func`` as the handler for jobs named ``name``."""

    def decorator(func: Handler) -> Handler:
        _handlers[name] = func
        return func

    return decorator


def handlers() -> dict[str, Handler]:
    """Return a snapshot of the current name -> handler mapping."""

    return dict(_handlers)


__all__ = ["Handler", "handlers", "job"]
