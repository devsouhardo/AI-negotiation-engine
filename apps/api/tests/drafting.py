"""Draft an ask the way production does, for API tests (#754).

``POST /negotiations/{id}/draft`` only queues the ``draft_ask`` job; the worker
writes the draft. ``post_draft`` posts, runs the queued job as the worker would
(inside the tenant's context), and answers with the message the job wrote, or a
409 carrying the job's ``draft_error``.

The written message is found by id, not position: messages sort by ``created_at``,
and every draft inside one test transaction shares ``now()``, so a redraft and the
first draft tie and either can come last (#789).
"""

from uuid import UUID

import httpx
from app.db.tenant import with_tenant
from app.jobs import draft_ask as draft_ask_job
from app.models.job import Job
from app.services.negotiations import DRAFT_JOB
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def run_draft_job(db: AsyncSession, tenant_id: UUID, negotiation_id: UUID) -> None:
    """Run the newest queued draft_ask job for ``negotiation_id``."""

    async with with_tenant(db, tenant_id):
        job = await db.scalar(
            select(Job)
            .where(
                Job.name == DRAFT_JOB,
                Job.status == "queued",
                Job.payload["negotiation_id"].astext == str(negotiation_id),
            )
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        assert job is not None, "POST /draft queued no draft_ask job"
        await draft_ask_job.draft_ask(db, job.payload)
        job.status = "done"


async def post_draft(
    client: httpx.AsyncClient,
    db: AsyncSession,
    negotiation_id: UUID,
    *,
    headers: dict[str, str],
) -> httpx.Response:
    before = await _outbound_ids(client, negotiation_id, headers=headers)
    response = await client.post(f"/negotiations/{negotiation_id}/draft", headers=headers)
    if response.status_code != httpx.codes.ACCEPTED:
        return response
    await run_draft_job(db, UUID(response.json()["tenant_id"]), negotiation_id)
    detail = (await client.get(f"/negotiations/{negotiation_id}", headers=headers)).json()
    if detail["draft_error"]:
        return httpx.Response(409, json={"type": "draft_failed", "detail": detail["draft_error"]})
    written = [
        message
        for message in detail["messages"]
        if message["direction"] == "out" and message["id"] not in before
    ]
    assert len(written) == 1, f"draft_ask job wrote {len(written)} outbound messages"
    return httpx.Response(200, json=written[0])


async def _outbound_ids(
    client: httpx.AsyncClient, negotiation_id: UUID, *, headers: dict[str, str]
) -> set[str]:
    response = await client.get(f"/negotiations/{negotiation_id}", headers=headers)
    if response.status_code != httpx.codes.OK:
        return set()
    return {m["id"] for m in response.json()["messages"] if m["direction"] == "out"}
