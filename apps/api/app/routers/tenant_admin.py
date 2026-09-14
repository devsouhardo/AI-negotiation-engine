"""Administrative tenant export and deletion endpoints."""

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.auth.deps import require
from app.auth.permissions import Permission
from app.auth.principal import Principal
from app.db.tenant import tenant_session
from app.errors import AppError, Conflict
from app.integrations.storage import Storage, get_storage
from app.jobs.queue import enqueue
from app.jobs.tenant_export import EXPORT_DOWNLOAD_EXPIRY_SECONDS
from app.models.tenant import Tenant
from app.models.tenant_export import TenantExport

router = APIRouter(tags=["tenant-admin"])


class TenantExportRead(BaseModel):
    """Tenant export metadata and, when available, its temporary download URL."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str
    storage_key: str | None
    manifest_sha256: str | None
    row_counts: dict[str, int] | None
    created_at: datetime
    updated_at: datetime
    download_url: str | None = None


class TenantExportEnqueueResponse(BaseModel):
    """Acknowledgement returned while an export job is queued."""

    export_id: UUID
    job_id: UUID
    status: str = "queued"


class TenantDeleteRequest(BaseModel):
    """The explicit tenant-slug confirmation required before deletion."""

    model_config = ConfigDict(extra="forbid")

    confirm: str


class TenantDeleteEnqueueResponse(BaseModel):
    """Acknowledgement returned while a deletion job is queued."""

    job_id: UUID
    status: str = "queued"


@router.post(
    "/tenant/export",
    response_model=TenantExportEnqueueResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_tenant_export(
    principal: Annotated[Principal, Depends(require(Permission.TENANT_EXPORT))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> TenantExportEnqueueResponse:
    """Queue a full tenant export without proxying its archive bytes."""

    export = TenantExport.new(principal.tenant_id)
    session.add(export)
    await session.flush()
    queued = await enqueue(
        session,
        "tenant_export",
        {"tenant_id": str(principal.tenant_id), "export_id": str(export.id)},
        f"tenant_export:{export.id}",
        tenant_id=principal.tenant_id,
    )
    if queued is None:
        raise Conflict("The tenant export is already queued", type="export_already_queued")
    return TenantExportEnqueueResponse(export_id=export.id, job_id=queued.id)


@router.get("/tenant/exports", response_model=list[TenantExportRead])
async def list_tenant_exports(
    _: Annotated[Principal, Depends(require(Permission.TENANT_EXPORT))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> list[TenantExportRead]:
    """List exports and presign completed archives for seven days."""

    rows = list(
        (await session.scalars(select(TenantExport).order_by(TenantExport.created_at.desc()))).all()
    )
    result: list[TenantExportRead] = []
    for row in rows:
        download_url = None
        if row.storage_key is not None and row.status == "completed":
            download_url = await run_in_threadpool(
                storage.presign_get,
                row.storage_key,
                EXPORT_DOWNLOAD_EXPIRY_SECONDS,
            )
        result.append(
            TenantExportRead(
                id=row.id,
                status=row.status,
                storage_key=row.storage_key,
                manifest_sha256=row.manifest_sha256,
                row_counts=row.row_counts,
                created_at=row.created_at,
                updated_at=row.updated_at,
                download_url=download_url,
            )
        )
    return result


@router.post(
    "/tenant/delete",
    response_model=TenantDeleteEnqueueResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_tenant_delete(
    body: TenantDeleteRequest,
    principal: Annotated[Principal, Depends(require(Permission.TENANT_DELETE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> TenantDeleteEnqueueResponse:
    """Queue deletion only after a fresh export and exact slug confirmation."""

    tenant = await session.scalar(select(Tenant).where(Tenant.id == principal.tenant_id))
    if tenant is None:
        raise AppError(
            "The tenant is not provisioned",
            status=404,
            type="tenant_not_found",
            title="Tenant not found",
        )
    if body.confirm != tenant.slug:
        raise AppError(
            "The confirmation must exactly match the tenant slug",
            status=422,
            type="confirmation_required",
            title="Confirmation required",
        )

    fresh_after = datetime.now(UTC) - timedelta(hours=24)
    export = await session.scalar(
        select(TenantExport)
        .where(
            TenantExport.tenant_id == principal.tenant_id,
            TenantExport.status == "completed",
            TenantExport.storage_key.is_not(None),
            TenantExport.created_at >= fresh_after,
        )
        .order_by(TenantExport.created_at.desc())
        .limit(1)
    )
    if export is None:
        raise AppError(
            "A completed export from the last 24 hours is required",
            status=409,
            type="export_required",
            title="Export required",
        )

    queued = await enqueue(
        session,
        "tenant_delete",
        {
            "tenant_id": str(principal.tenant_id),
            "actor_id": str(principal.user_id),
            "confirm": tenant.slug,
        },
        f"tenant_delete:{principal.tenant_id}",
        tenant_id=principal.tenant_id,
    )
    if queued is None:
        raise Conflict("The tenant deletion is already queued", type="deletion_already_queued")
    return TenantDeleteEnqueueResponse(job_id=queued.id)


__all__ = [
    "TenantDeleteEnqueueResponse",
    "TenantDeleteRequest",
    "TenantExportEnqueueResponse",
    "TenantExportRead",
    "router",
]
