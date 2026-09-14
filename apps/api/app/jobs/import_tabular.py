"""Job handler: run a queued tabular import to completion.

The worker already runs this handler inside ``with_tenant`` (``job.tenant_id``
was set at enqueue time), so ``run_import`` only needs the run's id.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.registry import job
from app.logging import get_logger
from app.services.import_tabular import run_import


@job("import_tabular")
async def import_tabular(session: AsyncSession, payload: dict[str, object]) -> None:
    """Load the payload's import run and execute it."""

    raw_id = payload.get("import_run_id")
    if not isinstance(raw_id, str):
        get_logger().error("import_tabular payload has no import_run_id")
        return
    await run_import(session, UUID(raw_id))


__all__ = ["import_tabular"]
