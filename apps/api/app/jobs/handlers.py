"""Built-in job handlers. Importing this module registers them."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.registry import job


@job("noop")
async def noop(session: AsyncSession, payload: dict[str, object]) -> None:
    """Do nothing. Proves the worker loop can claim and complete a job."""

    del session, payload


__all__ = ["noop"]
