"""Built-in job handlers. Importing this module registers them."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.integrations.nylas import NylasClient, NylasError
from app.jobs.registry import job
from app.jobs.sync_mailbox import SYNC_JOB, sync_mailbox
from app.logging import get_logger
from app.models.mailbox import MailboxConnection


@job("noop")
async def noop(session: AsyncSession, payload: dict[str, object]) -> None:
    """Do nothing. Proves the worker loop can claim and complete a job."""

    del session, payload


@job(SYNC_JOB)
async def sync_one_mailbox(session: AsyncSession, payload: dict[str, object]) -> None:
    """Sync the mailbox named in the payload.

    A provider failure is deliberately not re-raised. The worker runs handlers
    inside ``with_tenant``, so raising would roll back the failure that
    ``sync_mailbox`` just recorded on the connection. The connection keeps its
    cursor and its error, and the next scheduled sync is the retry.
    """

    logger = get_logger()
    settings = get_settings()
    if not settings.NYLAS_ENABLED:
        logger.info("mailbox sync skipped, NYLAS_ENABLED is false")
        return

    raw_id = payload.get("mailbox_connection_id")
    if not isinstance(raw_id, str):
        logger.error("mailbox sync payload has no mailbox_connection_id")
        return
    mailbox = await session.get(MailboxConnection, UUID(raw_id))
    if mailbox is None:
        # Disconnected between enqueue and run. Nothing to do, and nothing wrong.
        logger.info("mailbox sync skipped, connection is gone", mailbox_id=raw_id)
        return

    try:
        client = NylasClient.from_settings(settings, session=session)
    except NylasError as exc:
        logger.error("mailbox sync misconfigured", error=str(exc))
        return

    result = await sync_mailbox(session, client, mailbox)
    if result.failed:
        logger.error(
            "mailbox sync failed",
            mailbox_id=raw_id,
            queued=result.queued,
            retryable=result.error.retryable if result.error else None,
            error=str(result.error),
        )
    else:
        logger.info("mailbox sync complete", mailbox_id=raw_id, queued=result.queued)


__all__ = ["noop", "sync_one_mailbox"]
