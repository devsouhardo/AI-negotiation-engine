"""Responses and 5xx over the last five minutes, for the 5xx-rate alert (#658).

The API runs as one uvicorn process (infra/dokploy/compose.yml), so this process's
counts are the API's. ``GET /metrics-lite`` reports them.
"""

import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_WINDOW_SECONDS = 300
_SERVER_ERROR = 500


class RecentResponses:
    """Per-second response and 5xx counts, kept for five minutes."""

    def __init__(self) -> None:
        self._seconds: dict[int, list[int]] = {}

    def record(self, status: int, now: float | None = None) -> None:
        second = int(time.monotonic() if now is None else now)
        counts = self._seconds.setdefault(second, [0, 0])
        counts[0] += 1
        counts[1] += status >= _SERVER_ERROR
        for old in [s for s in self._seconds if s <= second - _WINDOW_SECONDS]:
            del self._seconds[old]

    def totals(self, now: float | None = None) -> tuple[int, int]:
        """(responses, 5xx) in the last five minutes."""

        since = int(time.monotonic() if now is None else now) - _WINDOW_SECONDS
        recent = [counts for second, counts in self._seconds.items() if second > since]
        return sum(c[0] for c in recent), sum(c[1] for c in recent)


class ResponseCountMiddleware:
    """Record every response's status in ``RecentResponses``; registered outermost."""

    def __init__(self, app: ASGIApp, recent: RecentResponses) -> None:
        self.app = app
        self.recent = recent

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def counting_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                self.recent.record(int(message["status"]))
            await send(message)

        await self.app(scope, receive, counting_send)
