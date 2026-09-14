"""Start idempotent tabular imports into the procurement ledger.

Only ``POST /imports`` lands here for issue 195. Issue 196 adds the ``GET``
routes onto this same router once this PR has merged.
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import AppError, Conflict, NotFound
from app.integrations.storage import Storage, get_storage
from app.integrations.tabular import TabularParseError
from app.integrations.tabular import parse as parse_tabular
from app.jobs.queue import enqueue
from app.models.document import Document
from app.models.import_mapping import ImportMapping, TaxConvention, Template
from app.models.import_run import ImportRun, ImportStatus
from app.services.audit import audit
from app.services.import_mapping import validate_mapping

router = APIRouter(prefix="/imports", tags=["imports"])

_RUNNING_STATUSES = (ImportStatus.QUEUED.value, ImportStatus.RUNNING.value)


class ImportCreate(BaseModel):
    """The document and mapping pair that starts one import run."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    mapping_id: UUID


class ImportRunRead(BaseModel):
    """The created run, returned while it is still queued or running."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    document_id: UUID
    mapping_id: UUID
    job_id: UUID | None
    status: str
    rows_total: int
    inserted: int
    updated: int
    skipped: int
    rejected: int
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None


def _mapping_invalid(missing_required: list[str], unknown_columns: list[str]) -> AppError:
    return AppError(
        "The mapping does not satisfy its template's requirements against this document",
        status=422,
        type="mapping_invalid",
        title="Mapping invalid",
        extensions={"missing_required": missing_required, "unknown_columns": unknown_columns},
    )


def _already_running(document_id: UUID, mapping_id: UUID) -> Conflict:
    return Conflict(
        f"An import for document {document_id} and mapping {mapping_id} is already running",
        type="import_already_running",
        title="Import already running",
    )


@router.post("", response_model=ImportRunRead, status_code=202)
async def start_import(
    payload: ImportCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> ImportRun:
    """Create a queued import run and enqueue its job, or replay a 409/422/404."""

    document = await session.scalar(select(Document).where(Document.id == payload.document_id))
    if document is None:
        raise NotFound(f"Document {payload.document_id} was not found")
    mapping = await session.scalar(
        select(ImportMapping).where(ImportMapping.id == payload.mapping_id)
    )
    if mapping is None:
        raise NotFound(f"Import mapping {payload.mapping_id} was not found")

    running = await session.scalar(
        select(ImportRun).where(
            ImportRun.document_id == document.id,
            ImportRun.mapping_id == mapping.id,
            ImportRun.status.in_(_RUNNING_STATUSES),
        )
    )
    if running is not None:
        raise _already_running(document.id, mapping.id)

    try:
        parsed = await run_in_threadpool(parse_tabular, storage, document.storage_key)
    except TabularParseError:
        # The mapping cannot be checked against a document that will not parse;
        # the queued job runs the same parse and records the run as failed.
        parsed = None

    if parsed is not None:
        validation = validate_mapping(
            Template(mapping.template),
            mapping.column_map,
            parsed.columns,
            TaxConvention(mapping.tax_convention),
            currency_default=mapping.currency_default,
            site_default=mapping.site_default,
        )
        if not validation.ok:
            raise _mapping_invalid(validation.missing_required, validation.unknown_columns)

    run = ImportRun.new(
        tenant_id=principal.tenant_id,
        document_id=document.id,
        mapping_id=mapping.id,
    )
    session.add(run)
    await session.flush()

    idempotency_key = f"import:{document.id}:{mapping.id}"
    queued_job = await enqueue(
        session,
        "import_tabular",
        {"import_run_id": str(run.id)},
        idempotency_key,
        tenant_id=principal.tenant_id,
    )
    if queued_job is not None:
        run.job_id = queued_job.id
        await session.flush()

    await audit(
        session,
        action="import.started",
        entity_type="import_run",
        entity_id=run.id,
        after={
            "document_id": str(document.id),
            "mapping_id": str(mapping.id),
            "status": run.status,
        },
        actor=principal,
    )
    await session.flush()
    return run


__all__ = ["router"]
