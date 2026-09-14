"""Daily cleanup of completed job rows: the queue table is otherwise unbounded."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.registry import job
from app.logging import get_logger
from app.models.job import Job

_RETENTION_DAYS = 30


@job("job_cleanup")
async def job_cleanup(session: AsyncSession, payload: dict[str, object]) -> None:
    """Delete ``done`` jobs whose last update is older than 30 days."""

    del payload
    cutoff = datetime.now(UTC) - timedelta(days=_RETENTION_DAYS)
    result = await session.execute(delete(Job).where(Job.status == "done", Job.updated_at < cutoff))
    deleted_count = int(getattr(result, "rowcount", 0) or 0)
    get_logger().info("job_cleanup_complete", deleted_count=deleted_count)


__all__ = ["job_cleanup"]
