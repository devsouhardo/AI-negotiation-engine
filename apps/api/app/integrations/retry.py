"""The one retry loop every external client shares.

Storage, Nylas and the LLM provider each used to carry their own private
backoff loop. This module is the only place ``asyncio.sleep`` is called for a
retry, so a test that wants to skip real wall-clock delays only has one
function to patch, and a test that wants to count attempts only has one place
to look. Every retryable client SDK's own built-in retry is disabled at
construction (Vertex's ``HttpRetryOptions(attempts=1)``, boto3's
``retries={"max_attempts": 0}``) so this loop is the sole, countable retry
mechanism; nothing above or below it retries a second time.

When ``session`` is given, every real attempt (success or failure) writes one
``audit_log`` row with ``action="external_call"``, so attempt counts are
visible in the ledger and not only in test doubles. The write is best-effort:
a caller with no open tenant context (``with_tenant`` never entered) logs and
continues rather than failing the call it is only meant to observe.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.audit import audit

__all__ = ["DEFAULT_ATTEMPTS", "DEFAULT_BASE_SECONDS", "retry_async"]

LOGGER = logging.getLogger(__name__)

DEFAULT_ATTEMPTS = 5
DEFAULT_BASE_SECONDS = 1.0


async def _record_attempt(
    session: AsyncSession,
    *,
    service: str,
    attempt: int,
    error: Exception | None,
) -> None:
    try:
        await audit(
            session,
            action="external_call",
            entity_type="external_call",
            entity_id=None,
            after={
                "service": service,
                "attempt": attempt,
                "status": "error" if error is not None else "ok",
                "error": None if error is None else str(error)[:500],
            },
        )
    except Exception:
        LOGGER.exception("failed to write external_call audit row", extra={"service": service})


async def retry_async[T](  # noqa: PLR0913 -- retry policy exposes each shared policy seam
    fn: Callable[[], Awaitable[T]],
    *,
    attempts: int = DEFAULT_ATTEMPTS,
    base: float = DEFAULT_BASE_SECONDS,
    retry_on: Callable[[Exception], bool],
    session: AsyncSession | None = None,
    service: str = "external",
) -> T:
    """Call ``fn`` up to ``attempts`` times with ``base * 2**n`` backoff.

    Retries only when ``retry_on`` accepts the raised exception; a non-4xx
    transport failure is typically retryable, a 4xx never is. The final
    attempt always re-raises, whatever ``retry_on`` says, since there is
    nothing left to retry into.
    """

    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            result = await fn()
        except Exception as exc:
            last_error = exc
            if session is not None:
                await _record_attempt(session, service=service, attempt=attempt, error=exc)
            if attempt >= attempts or not retry_on(exc):
                raise
            await asyncio.sleep(base * 2 ** (attempt - 1))
            continue
        if session is not None:
            await _record_attempt(session, service=service, attempt=attempt, error=None)
        return result
    raise AssertionError("unreachable") from last_error
