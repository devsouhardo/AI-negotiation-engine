"""Presigned uploads and storage-backed document finalization."""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.auth.deps import require
from app.auth.permissions import Permission
from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import AppError, Conflict, NotFound
from app.integrations.retry import retry_async
from app.integrations.storage import (
    MAX_UPLOAD_SIZE,
    PRESIGN_EXPIRY_SECONDS,
    ObjectInfo,
    Storage,
    build_storage_key,
    get_storage,
    is_retryable_storage_error,
)
from app.jobs.queue import enqueue
from app.logging import get_logger
from app.models.document import TABULAR_MIMES, Document, DocumentKind
from app.models.supplier import Supplier
from app.routers.documents import DocumentRead
from app.schemas.uploads import DocumentCreate, UploadRequest, UploadResponse
from app.services.audit import audit, snapshot
from app.services.settings import lock_region

router = APIRouter(tags=["uploads"])
logger = get_logger()

_PDF = "application/pdf"
# The file types a buyer may label with each kind at upload (#772). An uploaded .eml is
# split into its attachments, so it is never labelled; it goes in as "not sure".
KIND_MIMES: dict[DocumentKind, frozenset[str]] = {
    DocumentKind.QUOTE: frozenset({_PDF}),
    DocumentKind.CONTRACT: frozenset({_PDF}),
    DocumentKind.INVOICE: frozenset({_PDF}) | TABULAR_MIMES,
    DocumentKind.PO: TABULAR_MIMES,
    DocumentKind.ITEM_LIST: TABULAR_MIMES,
}

_ALLOWED_MIMES = frozenset(
    {
        "application/pdf",
        "text/csv",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
        "message/rfc822",
    }
)


def _hash_object(storage: Storage, key: str) -> str:
    digest = hashlib.sha256()
    for chunk in storage.open_stream(key):
        digest.update(chunk)
    return digest.hexdigest()


@router.post("/uploads", response_model=UploadResponse)
async def create_upload(
    body: UploadRequest,
    principal: Annotated[Principal, Depends(require(Permission.DOCUMENT_WRITE))],
    storage: Annotated[Storage, Depends(get_storage)],
) -> UploadResponse:
    """Prepare a direct browser PUT into the caller's tenant prefix."""

    if body.size > MAX_UPLOAD_SIZE:
        raise AppError(
            "The upload exceeds the 50 MiB limit",
            status=413,
            type="upload_too_large",
            title="Upload too large",
        )
    if body.mime not in _ALLOWED_MIMES:
        raise AppError(
            f"Unsupported upload media type: {body.mime}",
            status=415,
            type="unsupported_media_type",
            title="Unsupported media type",
        )

    key = build_storage_key(principal.tenant_id, body.filename)
    upload_url = await run_in_threadpool(storage.presign_put, key, body.mime, body.size)
    return UploadResponse(
        upload_url=upload_url,
        storage_key=key,
        expires_at=datetime.now(UTC) + timedelta(seconds=PRESIGN_EXPIRY_SECONDS),
    )


@router.post("/documents", response_model=DocumentRead, status_code=201)
async def finalize_document(
    body: DocumentCreate,
    response: Response,
    session: Annotated[AsyncSession, Depends(tenant_session)],
    storage: Annotated[Storage, Depends(get_storage)],
    principal: Annotated[Principal, Depends(current_principal)],
) -> DocumentRead:
    """Hash a completed storage object and create its document metadata row."""

    tenant_prefix = f"t/{principal.tenant_id}/"
    if not body.storage_key.startswith(tenant_prefix):
        raise NotFound("Document not found")

    if body.supplier_id is not None:
        # RLS scopes this lookup to the caller's tenant, so a supplier_id
        # from another tenant resolves to None here, not their row.
        supplier = await session.scalar(select(Supplier.id).where(Supplier.id == body.supplier_id))
        if supplier is None:
            raise NotFound(f"Supplier {body.supplier_id} was not found")

    async def _head() -> ObjectInfo | None:
        return await run_in_threadpool(storage.head, body.storage_key)

    object_info = await retry_async(
        _head,
        retry_on=is_retryable_storage_error,
        session=session,
        service="storage.head",
    )
    if object_info is None:
        raise Conflict(
            "The upload has not completed",
            type="upload_incomplete",
            title="Upload incomplete",
        )
    if object_info.size > MAX_UPLOAD_SIZE:
        raise AppError(
            "The upload exceeds the 50 MiB limit",
            status=413,
            type="upload_too_large",
            title="Upload too large",
        )

    allowed = None if body.kind is None else KIND_MIMES.get(body.kind)
    if body.kind is not None and allowed is not None and object_info.mime not in allowed:
        raise AppError(
            f"A {body.kind.value} cannot be uploaded as {object_info.mime}",
            status=422,
            type="kind_mime_mismatch",
            title="File type does not fit the chosen kind",
        )

    sha256 = await run_in_threadpool(_hash_object, storage, body.storage_key)
    document = Document.new(
        tenant_id=principal.tenant_id,
        storage_key=body.storage_key,
        filename=body.filename,
        mime=object_info.mime,
        size=object_info.size,
        sha256=sha256,
        source=body.source.value,
        supplier_id=body.supplier_id,
        kind=(DocumentKind.UNKNOWN if body.kind is None else body.kind).value,
        status="received",
        # A kind the buyer chose wins over the classifier (#772).
        meta={} if body.kind is None else {"kind_source": "user"},
    )
    try:
        async with session.begin_nested():
            session.add(document)
            await session.flush()
    except IntegrityError:
        existing = await session.scalar(
            select(Document).where(
                Document.tenant_id == principal.tenant_id,
                Document.sha256 == sha256,
            )
        )
        if existing is None:
            raise
        response.status_code = 200
        logger.info(
            "document_finalize_duplicate",
            storage_key=body.storage_key,
            sha256=sha256,
        )
        return DocumentRead.model_validate(existing)
    await lock_region(session, principal.tenant_id)

    # Every other document-creation path (CSV import, email ingestion) already
    # enqueues its own parse; a plain upload was the one path that never did,
    # leaving it stuck at "received" forever.
    await enqueue(
        session,
        "parse_document",
        {"document_id": str(document.id)},
        idempotency_key=f"parse_document:{document.id}",
        tenant_id=principal.tenant_id,
    )

    await audit(
        session,
        action="document.created",
        entity_type="document",
        entity_id=document.id,
        after=cast("dict[str, object]", snapshot(document)),
        actor=principal,
    )
    await session.flush()
    logger.info("document_created", storage_key=body.storage_key, sha256=sha256)
    return DocumentRead.model_validate(document)


__all__ = ["router"]
