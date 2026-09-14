"""Admin-triggered retention preview and sweep endpoint."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require
from app.auth.permissions import Permission
from app.auth.principal import Principal
from app.db.tenant import tenant_session
from app.logging import get_logger
from app.models.tenant_settings import TenantSettings
from app.services.retention import purge, select_expired

router = APIRouter(tags=["retention"])
_BATCH_SIZE = 200


class RetentionRunResponse(BaseModel):
    """Summary of a manual retention preview or bounded sweep."""

    dry_run: bool
    candidate_count: int
    candidate_ids: list[UUID]
    purged_count: int
    blocked_count: int
    continuation_enqueued: bool


@router.post("/retention/run", response_model=RetentionRunResponse)
async def run_retention(
    principal: Annotated[Principal, Depends(require(Permission.SETTINGS_WRITE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    dry_run: Annotated[bool, Query()] = True,
) -> RetentionRunResponse:
    """Preview or run one bounded retention batch for the caller's tenant."""

    settings = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == principal.tenant_id)
    )
    if settings is None:
        return RetentionRunResponse(
            dry_run=dry_run,
            candidate_count=0,
            candidate_ids=[],
            purged_count=0,
            blocked_count=0,
            continuation_enqueued=False,
        )

    now = datetime.now(UTC)
    if dry_run:
        candidates = await select_expired(session, settings, now)
        get_logger().info(
            "retention_dry_run",
            tenant_id=str(principal.tenant_id),
            candidate_count=len(candidates),
            candidate_ids=[str(document.id) for document in candidates],
        )
        return RetentionRunResponse(
            dry_run=True,
            candidate_count=len(candidates),
            candidate_ids=[document.id for document in candidates],
            purged_count=0,
            blocked_count=0,
            continuation_enqueued=False,
        )

    candidates = await select_expired(session, settings, now, limit=_BATCH_SIZE + 1)
    batch = candidates[:_BATCH_SIZE]
    result = await purge(session, batch, now=now)
    continuation_enqueued = False
    if len(candidates) > _BATCH_SIZE and batch:
        from app.jobs.retention import _enqueue_continuation  # noqa: PLC0415

        last = batch[-1]
        await _enqueue_continuation(
            session,
            principal.tenant_id,
            cursor_created_at=last.created_at,
            cursor_id=last.id,
        )
        continuation_enqueued = True
    return RetentionRunResponse(
        dry_run=False,
        candidate_count=len(candidates),
        candidate_ids=[document.id for document in batch],
        purged_count=len(result.purged_ids),
        blocked_count=len(result.blocked_ids),
        continuation_enqueued=continuation_enqueued,
    )


__all__ = ["RetentionRunResponse", "router"]
