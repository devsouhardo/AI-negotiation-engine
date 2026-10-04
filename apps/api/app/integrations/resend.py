"""Resend transactional email for messages to APRON's own users (#268).

Never supplier-facing: the only send path a supplier can see is
``app.tools.send``. This client carries the weekly digest to tenant members
and nothing else. Resend's ``Idempotency-Key`` header makes a retried send
return the original message instead of a duplicate.
"""

import httpx

from app.config import get_settings

_ENDPOINT = "https://api.resend.com/emails"
_TIMEOUT = httpx.Timeout(30, connect=10)


class ResendNotConfigured(RuntimeError):  # noqa: N818 -- named for the condition, like the codebase's other errors
    """``RESEND_API_KEY`` or ``DIGEST_FROM`` is unset in this deployment."""


class ResendError(RuntimeError):
    """Resend refused or could not be reached. ``status`` is 0 for a transport error."""

    def __init__(self, message: str, *, status: int = 0, retry_after: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        """False for a bad key or a rejected message: waiting will not fix either."""

        return self.status in {0, 429} or self.status >= 500  # noqa: PLR2004


def configured() -> bool:
    settings = get_settings()
    return settings.RESEND_API_KEY is not None and bool(settings.DIGEST_FROM)


async def send(*, to: str, subject: str, html: str, text: str, idempotency_key: str) -> str:
    """Send one email and return Resend's message id."""

    settings = get_settings()
    if settings.RESEND_API_KEY is None or not settings.DIGEST_FROM:
        raise ResendNotConfigured("RESEND_API_KEY and DIGEST_FROM are required to send")
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        try:
            response = await client.post(
                _ENDPOINT,
                headers={
                    "Authorization": f"Bearer {settings.RESEND_API_KEY.get_secret_value()}",
                    "Idempotency-Key": idempotency_key,
                },
                json={
                    "from": settings.DIGEST_FROM,
                    "to": [to],
                    "subject": subject,
                    "html": html,
                    "text": text,
                },
            )
        except httpx.TransportError as exc:
            raise ResendError(f"Resend unreachable: {exc}") from exc
        if response.is_error:
            raise ResendError(
                f"Resend returned {response.status_code}",
                status=response.status_code,
                retry_after=response.headers.get("Retry-After"),
            )
        return str(response.json()["id"])


__all__ = ["ResendError", "ResendNotConfigured", "configured", "send"]
