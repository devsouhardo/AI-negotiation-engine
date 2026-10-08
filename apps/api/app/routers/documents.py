"""Tenant-scoped document listing, inspection, and retention deletion."""

from datetime import datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, computed_field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.auth.deps import require_role
from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import AppError, Conflict, NotFound
from app.integrations.storage import Storage, get_storage
from app.integrations.tabular import parse as parse_tabular
from app.models.document import (
    TABULAR_MIMES,
    Document,
    DocumentChunk,
    DocumentKind,
    DocumentSource,
    DocumentStatus,
)
from app.rules.names import email_display_name
from app.schemas.document_columns import DocumentColumnsRead
from app.services.audit import audit, snapshot

router = APIRouter(tags=["documents"])


class DocumentRead(BaseModel):
    """Public metadata for one stored document."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    storage_key: str
    filename: str | None
    mime: str | None
    size: int | None
    sha256: str
    source: DocumentSource
    supplier_id: UUID | None
    kind: DocumentKind
    status: DocumentStatus
    parent_document_id: UUID | None
    message_id: str | None
    raw_deleted_at: datetime | None
    meta: dict[str, object]
    created_at: datetime
    updated_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def display_name(self) -> str | None:
        """An email's subject, else the filename; the filename itself is unchanged (#605)."""

        subject = self.meta.get("subject") if self.kind == DocumentKind.EMAIL else None
        name = email_display_name(subject) if isinstance(subject, str) else None
        return name or self.filename


class DocumentDetail(DocumentRead):
    """Document metadata with the number of chunks and child documents."""

    chunks_count: int
    children: list[DocumentRead]


class DocumentPipelineRead(BaseModel):
    """Visible per-stage processing status for one document."""

    document_id: UUID
    status: DocumentStatus
    pipeline: dict[str, dict[str, object]]


class DocumentPage(BaseModel):
    """A bounded document listing."""

    items: list[DocumentRead]
    total: int
    limit: int
    offset: int


@router.get("/documents", response_model=DocumentPage)
async def list_documents(  # noqa: PLR0913, PLR0917 -- list filters and pagination are the API contract
    session: Annotated[AsyncSession, Depends(tenant_session)],
    kind: DocumentKind | None = None,
    status: DocumentStatus | None = None,
    supplier_id: UUID | None = None,
    source: DocumentSource | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
) -> DocumentPage:
    """List document metadata using RLS for tenant isolation."""

    filters = []
    if kind is not None:
        filters.append(Document.kind == kind.value)
    if status is not None:
        filters.append(Document.status == status.value)
    if supplier_id is not None:
        filters.append(Document.supplier_id == supplier_id)
    if source is not None:
        filters.append(Document.source == source.value)

    count_statement = select(func.count()).select_from(Document).where(*filters)
    total = int(await session.scalar(count_statement) or 0)
    statement = (
        select(Document)
        .where(*filters)
        .order_by(Document.created_at.desc(), Document.id.desc())
        .limit(limit)
        .offset(offset)
    )
    documents = (await session.scalars(statement)).all()
    return DocumentPage(
        items=[DocumentRead.model_validate(document) for document in documents],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/documents/{document_id}", response_model=DocumentDetail)
async def get_document(
    document_id: UUID,
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> DocumentDetail:
    """Return document metadata, chunk count, and child documents."""

    document = await session.scalar(select(Document).where(Document.id == document_id))
    if document is None:
        raise NotFound("Document not found")
    chunks_count = int(
        await session.scalar(
            select(func.count())
            .select_from(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
        )
        or 0
    )
    children = (
        await session.scalars(
            select(Document)
            .where(Document.parent_document_id == document_id)
            .order_by(Document.created_at, Document.id)
        )
    ).all()
    return DocumentDetail(
        **DocumentRead.model_validate(document).model_dump(),
        chunks_count=chunks_count,
        children=[DocumentRead.model_validate(child) for child in children],
    )


@router.get("/documents/{document_id}/pipeline", response_model=DocumentPipelineRead)
async def get_document_pipeline(
    document_id: UUID,
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> DocumentPipelineRead:
    """Return the pipeline stages recorded on a tenant's document."""
    document = await session.scalar(select(Document).where(Document.id == document_id))
    if document is None:
        raise NotFound("Document not found")
    raw_pipeline = document.meta.get("pipeline", {})
    pipeline = raw_pipeline if isinstance(raw_pipeline, dict) else {}
    return DocumentPipelineRead(
        document_id=document.id,
        status=DocumentStatus(document.status),
        pipeline=pipeline,
    )


@router.get("/documents/{document_id}/columns", response_model=DocumentColumnsRead)
async def get_document_columns(
    document_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> DocumentColumnsRead:
    """Return detected columns and three parsed sample rows for a tabular document."""

    document = await session.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.tenant_id == principal.tenant_id,
        )
    )
    if document is None:
        raise NotFound("Document not found")
    if document.mime not in TABULAR_MIMES:
        raise AppError(
            f"Unsupported document media type: {document.mime}",
            status=415,
            type="unsupported_media_type",
            title="Unsupported media type",
        )

    parsed = await run_in_threadpool(parse_tabular, storage, document.storage_key)
    return DocumentColumnsRead(columns=parsed.columns, sample=parsed.sample[:3])


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(
    document_id: UUID,
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Response:
    """Delete a raw document only after quarantine or processing failure."""

    document = await session.scalar(select(Document).where(Document.id == document_id))
    if document is None:
        raise NotFound("Document not found")
    if document.status not in {DocumentStatus.QUARANTINED, DocumentStatus.FAILED}:
        raise Conflict(
            "Only quarantined or failed documents can be deleted",
            type="document_delete_forbidden",
            title="Document cannot be deleted",
        )

    before = snapshot(document)
    await audit(
        session,
        action="document.delete",
        entity_type="document",
        entity_id=document.id,
        before=cast("dict[str, object]", before),
        actor=principal,
    )
    await session.delete(document)
    await session.flush()
    return Response(status_code=204)


__all__ = ["router"]
