"""Pull new supplier mail out of a connected mailbox and queue it for ingest.

The cron runs ``mailbox.sync_all`` on ``SYNC_SCHEDULE``, which queues one
``mailbox.sync`` per connected mailbox with a folder. That job discovers
messages; it does not read them. For every message it has not seen it enqueues
one ``email.ingest`` job keyed by the provider's own message id, so a retried
sync, an overlapping run and a replayed page all collapse to the same row.
Fetching the raw MIME and writing the document is the ingest job's work, which
keeps a slow mailbox from blocking discovery. The handlers live in
``app/jobs/handlers.py``.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.nylas import NylasClient, NylasError
from app.jobs.queue import enqueue
from app.models.mailbox import MailboxConnection, MailboxStatus

__all__ = ["INGEST_JOB", "SYNC_ALL_JOB", "SYNC_JOB", "SYNC_SCHEDULE", "SyncResult", "sync_mailbox"]

INGEST_JOB = "email.ingest"
SYNC_JOB = "mailbox.sync"
SYNC_ALL_JOB = "mailbox.sync_all"
# How often every connected mailbox is synced: the cron entry for SYNC_ALL_JOB
# and the per-slot idempotency key of each sync job both read it.
SYNC_SCHEDULE = "*/5 * * * *"

# One run pages this far and then stops, so a first sync over a large folder
# is spread across runs instead of holding a worker for minutes.
_MAX_PAGES_PER_RUN = 20
_MAX_ERROR_LENGTH = 1_024


@dataclass(frozen=True, slots=True)
class SyncResult:
    """What one sync run did, and what went wrong if anything did.

    The failure is returned rather than raised because the run records it on
    the connection row, and raising through ``with_tenant`` would roll that
    write back along with everything else in the transaction.
    """

    queued: int
    error: NylasError | None = None

    @property
    def failed(self) -> bool:
        return self.error is not None


def _idempotency_key(mailbox: MailboxConnection, message_id: str) -> str:
    """The stable key that makes re-enqueueing the same message a no-op."""

    return f"{INGEST_JOB}:{mailbox.grant_id}:{message_id}"


async def sync_mailbox(
    session: AsyncSession,
    client: NylasClient,
    mailbox: MailboxConnection,
) -> SyncResult:
    """Enqueue ingest jobs for messages newer than the last successful sync.

    Never raises for a provider failure: it writes the failure onto the
    connection and reports it, so the caller can commit that state and then
    decide whether to fail its job.
    """

    if mailbox.status != MailboxStatus.CONNECTED.value:
        return SyncResult(queued=0)
    if mailbox.folder_id is None:
        # Connected but the buyer has not picked a folder yet. Nothing to read.
        return SyncResult(queued=0)

    started_at = datetime.now(UTC)
    received_after = mailbox.last_synced_at
    cursor = mailbox.cursor
    queued = 0

    try:
        for _ in range(_MAX_PAGES_PER_RUN):
            page = await client.messages(
                mailbox.grant_id,
                folder_id=mailbox.folder_id,
                cursor=cursor,
                received_after=received_after,
            )
            for message in page.messages:
                job = await enqueue(
                    session,
                    INGEST_JOB,
                    # No grant_id: the jobs API returns payloads, and the
                    # ingest job reads the grant from the connection row.
                    {"mailbox_connection_id": str(mailbox.id), "message_id": message.id},
                    idempotency_key=_idempotency_key(mailbox, message.id),
                    tenant_id=mailbox.tenant_id,
                )
                if job is not None:
                    queued += 1
            cursor = page.next_cursor
            if cursor is None:
                break
    except NylasError as exc:
        mailbox.last_error = str(exc)[:_MAX_ERROR_LENGTH]
        if not exc.retryable:
            # An expired or revoked grant will not fix itself; stop syncing it
            # and surface the connection for a human to reconnect.
            mailbox.status = MailboxStatus.ERROR.value
        # Keep the cursor so the next run resumes on the page that failed.
        mailbox.cursor = cursor
        await session.flush()
        return SyncResult(queued=queued, error=exc)

    mailbox.cursor = cursor
    mailbox.last_error = None
    if cursor is None:
        # The folder is fully paged, so this run's start is the next run's floor.
        mailbox.last_synced_at = started_at
    await session.flush()
    return SyncResult(queued=queued)
