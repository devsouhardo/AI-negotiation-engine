"""Worker process entrypoint: ``python -m app.worker``.

Drains cleanly on SIGTERM/SIGINT so a container restart on the Dokploy host
never loses a job: the signal stops new dequeues and waits for running jobs
to finish before the process exits.
"""

import asyncio
import signal

import app.jobs.classify_document
import app.jobs.classify_reply
import app.jobs.cleanup
import app.jobs.contract_alerts
import app.jobs.draft_ask
import app.jobs.embed_document
import app.jobs.extract_contract
import app.jobs.extract_document
import app.jobs.fx
import app.jobs.handlers
import app.jobs.import_tabular
import app.jobs.match_items
import app.jobs.normalize
import app.jobs.parse_document
import app.jobs.pipeline
import app.jobs.realize_savings
import app.jobs.retention
import app.jobs.scan_opportunities
import app.jobs.supplier_score
import app.jobs.tenant_delete
import app.jobs.tenant_export
import app.jobs.weekly_digest  # noqa: F401 -- side-effect import registers job handlers
from app.config import get_settings
from app.jobs.cron import run_forever as run_cron_forever
from app.jobs.worker import Worker
from app.logging import configure_logging, get_logger
from app.observability.sentry import init_sentry


async def _run() -> None:
    settings = get_settings()
    configure_logging(settings)
    init_sentry(settings)
    logger = get_logger()

    worker = Worker()
    stop_requested = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop_requested.set)

    run_task = asyncio.create_task(worker.run())
    cron_task = asyncio.create_task(run_cron_forever(stop_requested))
    await stop_requested.wait()
    logger.info("worker shutdown requested", worker_id=worker.worker_id)
    await worker.shutdown()
    await run_task
    await cron_task


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
