"""Per-tenant, per-template import column-mapping endpoints."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.auth.deps import require_role
from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import AppError, Conflict, NotFound
from app.integrations.storage import Storage, get_storage
from app.integrations.tabular import parse as parse_tabular
from app.models.document import Document
from app.models.import_mapping import ImportMapping, Template
from app.schemas.import_mapping import (
    ImportMappingCreate,
    ImportMappingRead,
    MappingValidateRequest,
    MappingValidation,
)
from app.services.audit import audit, snapshot
from app.services.import_mapping import validate_mapping
from app.services.settings import get_or_create_settings

router = APIRouter(prefix="/import-mappings", tags=["import-mappings"])

_TABULAR_MIMES = frozenset(
    {
        "text/csv",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
    }
)


def _mapping_invalid(validation: MappingValidation) -> AppError:
    return AppError(
        "The mapping does not satisfy its template's requirements",
        status=422,
        type="mapping_invalid",
        title="Mapping invalid",
        extensions=validation.model_dump(),
    )


def _duplicate_name(existing: ImportMapping) -> Conflict:
    return Conflict(
        f"An import mapping named {existing.name!r} already exists",
        type="duplicate_name",
        title="Import mapping name already exists",
    )


async def _mapping_or_404(session: AsyncSession, mapping_id: UUID) -> ImportMapping:
    mapping = await session.scalar(select(ImportMapping).where(ImportMapping.id == mapping_id))
    if mapping is None:
        raise NotFound(f"Import mapping {mapping_id} was not found")
    return mapping


async def _find_by_name(
    session: AsyncSession, tenant_id: UUID, name: str, *, exclude: UUID | None = None
) -> ImportMapping | None:
    statement = select(ImportMapping).where(
        ImportMapping.tenant_id == tenant_id, ImportMapping.name == name
    )
    if exclude is not None:
        statement = statement.where(ImportMapping.id != exclude)
    mapping = await session.scalar(statement)
    return mapping


@router.get("", response_model=list[ImportMappingRead])
async def list_import_mappings(
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    template: Template | None = None,
) -> list[ImportMapping]:
    """List import mappings, optionally filtered by template."""

    statement = select(ImportMapping).order_by(ImportMapping.name)
    if template is not None:
        statement = statement.where(ImportMapping.template == template.value)
    return list((await session.scalars(statement)).all())


@router.post("", response_model=ImportMappingRead, status_code=201)
async def create_import_mapping(
    payload: ImportMappingCreate,
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ImportMapping:
    """Validate structurally, then persist a new mapping for the tenant."""

    validation = validate_mapping(
        payload.template,
        payload.column_map,
        None,
        payload.tax_convention,
        currency_default=payload.currency_default,
        site_default=payload.site_default,
    )
    if not validation.ok:
        raise _mapping_invalid(validation)

    existing = await _find_by_name(session, principal.tenant_id, payload.name)
    if existing is not None:
        raise _duplicate_name(existing)

    mapping = ImportMapping.new(
        tenant_id=principal.tenant_id,
        name=payload.name,
        template=payload.template.value,
        column_map=payload.column_map,
        tax_convention=payload.tax_convention.value,
        currency_default=payload.currency_default,
        site_default=payload.site_default,
    )
    try:
        async with session.begin_nested():
            session.add(mapping)
            await session.flush()
    except IntegrityError as exc:
        existing = await _find_by_name(session, principal.tenant_id, payload.name)
        if existing is not None:
            raise _duplicate_name(existing) from exc
        raise

    await session.refresh(mapping)
    await audit(
        session,
        action="import_mapping.created",
        entity_type="import_mapping",
        entity_id=mapping.id,
        after=cast("dict[str, object]", snapshot(mapping)),
        actor=principal,
    )
    await session.flush()
    return mapping


@router.get("/{mapping_id}", response_model=ImportMappingRead)
async def get_import_mapping(
    mapping_id: UUID,
    _: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ImportMapping:
    """Fetch one mapping; RLS makes a cross-tenant id look like a 404."""

    return await _mapping_or_404(session, mapping_id)


@router.put("/{mapping_id}", response_model=ImportMappingRead)
async def replace_import_mapping(
    mapping_id: UUID,
    payload: ImportMappingCreate,
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ImportMapping:
    """Replace the whole mapping and bump ``updated_at``."""

    mapping = await _mapping_or_404(session, mapping_id)
    validation = validate_mapping(
        payload.template,
        payload.column_map,
        None,
        payload.tax_convention,
        currency_default=payload.currency_default,
        site_default=payload.site_default,
    )
    if not validation.ok:
        raise _mapping_invalid(validation)

    if payload.name != mapping.name:
        existing = await _find_by_name(
            session, principal.tenant_id, payload.name, exclude=mapping.id
        )
        if existing is not None:
            raise _duplicate_name(existing)

    before = snapshot(mapping)
    mapping.name = payload.name
    mapping.template = payload.template.value
    mapping.column_map = payload.column_map
    mapping.tax_convention = payload.tax_convention.value
    mapping.currency_default = payload.currency_default
    mapping.site_default = payload.site_default

    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        existing = await _find_by_name(
            session, principal.tenant_id, mapping.name, exclude=mapping.id
        )
        if existing is not None:
            raise _duplicate_name(existing) from exc
        raise

    await session.refresh(mapping)
    await audit(
        session,
        action="import_mapping.updated",
        entity_type="import_mapping",
        entity_id=mapping.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(mapping)),
        actor=principal,
    )
    await session.flush()
    return mapping


@router.post("/validate", response_model=MappingValidation)
async def validate_import_mapping(
    document_id: UUID,
    payload: MappingValidateRequest,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> MappingValidation:
    """Validate a candidate mapping against one document's detected columns."""

    document = await session.scalar(select(Document).where(Document.id == document_id))
    if document is None:
        raise NotFound(f"Document {document_id} was not found")
    if document.mime not in _TABULAR_MIMES:
        raise AppError(
            f"Unsupported document media type: {document.mime}",
            status=415,
            type="unsupported_media_type",
            title="Unsupported media type",
        )

    parsed = await run_in_threadpool(parse_tabular, storage, document.storage_key)
    settings = await get_or_create_settings(session, principal.tenant_id)
    return validate_mapping(
        payload.template,
        payload.column_map,
        parsed.columns,
        payload.tax_convention,
        currency_default=payload.currency_default,
        site_default=payload.site_default,
        single_site=settings.single_site,
    )


__all__ = ["router"]
