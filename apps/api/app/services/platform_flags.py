"""Read global platform flags with a short in-process cache (#260)."""

import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.platform_flag import GATES_PASSED, PlatformFlag

CACHE_SECONDS = 60.0

# ponytail: one process-wide (value, expires_at) per flag name; a flag flips a
# few times a year, so 60 s of staleness is the spec, not a shortcut.
_cache: dict[str, tuple[bool, float]] = {}


def reset_cache() -> None:
    """Forget cached flag values (tests, and the gates script after a write)."""

    _cache.clear()


async def is_set(session: AsyncSession, name: str) -> bool:
    """Whether the flag exists with a JSON ``true`` value, cached 60 seconds."""

    cached = _cache.get(name)
    now = time.monotonic()
    if cached is not None and cached[1] > now:
        return cached[0]
    value = await session.scalar(select(PlatformFlag.value).where(PlatformFlag.name == name))
    result = value is True
    _cache[name] = (result, now + CACHE_SECONDS)
    return result


async def gates_passed(session: AsyncSession) -> bool:
    return await is_set(session, GATES_PASSED)


__all__ = ["CACHE_SECONDS", "gates_passed", "is_set", "reset_cache"]
