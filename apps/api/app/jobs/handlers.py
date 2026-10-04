"""Built-in job handlers. Importing this module registers them."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.tenant import with_tenant
from app.integrations.email_inbound import ingest_raw_email
from app.integrations.nylas import NylasClient, NylasError
from app.jobs.cron import latest_slot
from app.jobs.queue import enqueue
from app.jobs.registry import job
from app.jobs.sync_mailbox import (
    INGEST_JOB,
    SYNC_ALL_JOB,
    SYNC_JOB,
    SYNC_SCHEDULE,
    sync_mailbox,
)
from app.logging import get_logger
from app.models.mailbox import MailboxConnection, MailboxStatus
from app.models.tenant import Tenant


@job("noop")
async def noop(session: AsyncSession, payload: dict[str, object]) -> None:
    """Do nothing. Proves the worker loop can claim and complete a job."""

    del session, payload


@job(SYNC_ALL_JOB)
async def sync_all_mailboxes(session: AsyncSession, payload: dict[str, object]) -> None:
    """Queue one ``mailbox.sync`` per connected mailbox that has a folder.

    The cron runs this as a global job on ``SYNC_SCHEDULE``. Each sync job is
    keyed by mailbox and slot, so a retried fan-out in the same slot queues
    nothing twice. Does nothing while ``NYLAS_ENABLED`` is false.
    """

    del payload
    if not get_settings().NYLAS_ENABLED:
        return
    slot = latest_slot(SYNC_SCHEDULE, datetime.now(UTC)).isoformat()
    tenant_ids = list((await session.scalars(select(Tenant.id).order_by(Tenant.id))).all())
    # with_tenant owns each tenant's transaction; close the one the lookup began.
    await session.commit()
    for tenant_id in tenant_ids:
        async with with_tenant(session, tenant_id):
            mailbox_ids = await session.scalars(
                select(MailboxConnection.id).where(
                    MailboxConnection.tenant_id == tenant_id,
                    MailboxConnection.status == MailboxStatus.CONNECTED.value,
                    MailboxConnection.folder_id.is_not(None),
                )
            )
            for mailbox_id in mailbox_ids.all():
                await enqueue(
                    session,
                    SYNC_JOB,
                    {"mailbox_connection_id": str(mailbox_id)},
                    f"{SYNC_JOB}:{mailbox_id}:{slot}",
                    tenant_id=tenant_id,
                )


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


@job(INGEST_JOB)
async def ingest_synced_email(session: AsyncSession, payload: dict[str, object]) -> None:
    """Fetch one synced message's raw MIME and ingest it as a ``gmail`` document.

    Runs in the job's tenant context. A Nylas failure raises, so the queue
    retries a transient one and dead-letters one waiting will not fix.
    """

    raw_id = str(payload["mailbox_connection_id"])
    mailbox = await session.get(MailboxConnection, UUID(raw_id))
    if mailbox is None:
        get_logger().info("email ingest skipped, connection is gone", mailbox_id=raw_id)
        return
    client = NylasClient.from_settings(get_settings(), session=session)
    raw = await client.raw_mime(mailbox.grant_id, str(payload["message_id"]))
    tenant = await session.get_one(Tenant, mailbox.tenant_id)
    await ingest_raw_email(session, tenant, mailbox.email_address, raw, "gmail")


__all__ = ["ingest_synced_email", "noop", "sync_all_mailboxes", "sync_one_mailbox"]
