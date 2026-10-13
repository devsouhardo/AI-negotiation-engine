"""Tenant-scoped document listing, inspection, kind correction, and retention deletion."""

import re
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, computed_field
from sqlalchemy import (
    ColumnElement,
    and_,
    exists,
    func,
    literal,
    not_,
    or_,
    select,
)
from sqlalchemy import (
    cast as sql_cast,
)
from sqlalchemy.dialects.postgresql import JSONPATH
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.auth.deps import require, require_role
from app.auth.permissions import Permission
from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import AppError, Conflict, NotFound
from app.integrations.storage import Storage, get_storage
from app.integrations.tabular import parse as parse_tabular
from app.jobs.pipeline import start_pipeline
from app.models.document import (
    KIND_MIMES,
    TABULAR_MIMES,
    Document,
    DocumentChunk,
    DocumentKind,
    DocumentSource,
    DocumentStatus,
    SupplierMatch,
    set_status_and_audit,
)
from app.models.import_mapping import TaxConvention, Template
from app.models.import_run import ImportRun, ImportStatus
from app.models.job import Job
from app.models.review import ReviewItem, ReviewKind, ReviewStatus
from app.rules.names import email_display_name
from app.schemas.document_columns import DocumentColumnsRead
from app.schemas.review import DiscardAction
from app.services.audit import audit, snapshot
from app.services.import_mapping import template_targets, validate_mapping
from app.services.review import resolve

router = APIRouter(tags=["documents"])

# The mapping template a buyer's chosen kind fixes (the web's templateFromUpload).
_KIND_TEMPLATE = {
    DocumentKind.PO: Template.PO,
    DocumentKind.INVOICE: Template.INVOICE,
    DocumentKind.ITEM_LIST: Template.ITEM_MASTER,
}
# An "open original" link is good for this long: enough to open it, too short to share.
ORIGINAL_LINK_SECONDS = 300


def _squash(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _columns_to_map(document: "DocumentRead") -> int | None:
    """Required fields a waiting spreadsheet's headers do not fill by name (#784).

    Known only when the buyer chose the kind, which fixes the template. Counted as the
    mapping screen first shows them: a field whose header is its own name is mapped
    (components/mapping/fields.ts matchByName), tax exclusive, no default currency.
    """

    template = _KIND_TEMPLATE.get(document.kind)
    columns = document.meta.get("columns")
    if (
        template is None
        or document.meta.get("kind_source") != "user"
        or document.status != DocumentStatus.CLASSIFIED
        or document.mime not in TABULAR_MIMES
        or not isinstance(columns, list)
    ):
        return None
    detected = [str(column) for column in columns]
    by_name = {_squash(column): column for column in detected}
    column_map = {
        target.key: column
        for target in template_targets(template)
        if (column := by_name.get(_squash(target.label), by_name.get(_squash(target.key))))
        is not None
    }
    validation = validate_mapping(template, column_map, detected, TaxConvention.EXCLUSIVE)
    return len(validation.missing_required)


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

    @computed_field  # type: ignore[prop-decorator]
    @property
    def supplier_match(self) -> SupplierMatch | None:
        """How the supplier was matched, recorded when it was (#784); null without one."""

        value = self.meta.get("supplier_match")
        if self.supplier_id is None or not isinstance(value, str) or value not in SupplierMatch:
            return None
        return SupplierMatch(value)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def columns_to_map(self) -> int | None:
        """For "Map N columns" on a spreadsheet waiting for its mapping (#784)."""

        return _columns_to_map(self)


class DocumentKindChange(BaseModel):
    """A buyer's correction of what a document is (#784)."""

    model_config = ConfigDict(extra="forbid")

    kind: DocumentKind


class DocumentOriginal(BaseModel):
    """A short-lived link that opens the stored file itself."""

    url: str
    expires_at: datetime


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


class DocumentGroup(StrEnum):
    """Where a document stands for the buyer; every document is in exactly one (#772)."""

    WORKING = "working"
    NEEDS_YOU = "needs_you"
    HELD = "held"
    FAILED = "failed"
    DONE = "done"


class DocumentCounts(BaseModel):
    """How many documents match the filters, in total and per group."""

    total: int
    working: int
    needs_you: int
    held: int
    failed: int
    done: int


def _group_predicates() -> dict[DocumentGroup, ColumnElement[bool]]:
    """SQL predicates that partition documents by group.

    A spreadsheet waits at classified for its column mapping, so it needs the buyer until an
    import run exists; then it is working while a run is queued or running, done once a run
    finished, and failed when its runs only failed. An email waits at classified for good:
    its attachments are the work. A dead pipeline stage fails a document that has not
    finished.
    """

    status = Document.status
    classified = status == DocumentStatus.CLASSIFIED.value
    tabular = Document.mime.in_(TABULAR_MIMES)
    email = Document.kind == DocumentKind.EMAIL.value

    def run(*statuses: ImportStatus) -> ColumnElement[bool]:
        return exists().where(
            ImportRun.document_id == Document.id,
            ImportRun.status.in_([status.value for status in statuses]),
        )

    any_run = exists().where(ImportRun.document_id == Document.id)
    importing = run(ImportStatus.QUEUED, ImportStatus.RUNNING)
    imported = run(ImportStatus.DONE)
    import_failed = and_(run(ImportStatus.FAILED), not_(imported), not_(importing))
    dead = func.jsonb_path_exists(
        Document.meta, sql_cast(literal('$.pipeline.*.status ? (@ == "dead")'), JSONPATH)
    )
    settled = [
        DocumentStatus.QUARANTINED.value,
        DocumentStatus.EXTRACTED.value,
        DocumentStatus.REVIEW.value,
        DocumentStatus.FAILED.value,
    ]
    return {
        DocumentGroup.HELD: status == DocumentStatus.QUARANTINED.value,
        DocumentGroup.FAILED: or_(
            status == DocumentStatus.FAILED.value,
            and_(dead, status.not_in(settled)),
            and_(classified, tabular, not_(dead), import_failed),
        ),
        DocumentGroup.NEEDS_YOU: or_(
            status == DocumentStatus.REVIEW.value,
            and_(classified, tabular, not_(any_run), not_(dead)),
        ),
        DocumentGroup.DONE: or_(
            status == DocumentStatus.EXTRACTED.value,
            and_(
                classified,
                not_(dead),
                or_(and_(tabular, imported, not_(importing)), email),
            ),
        ),
        DocumentGroup.WORKING: and_(
            not_(dead),
            or_(
                status.in_([DocumentStatus.RECEIVED.value, DocumentStatus.PARSED.value]),
                and_(classified, not_(tabular), not_(email)),
                and_(classified, tabular, importing),
            ),
        ),
    }


def _filters(
    kind: DocumentKind | None,
    supplier_id: UUID | None,
    source: DocumentSource | None,
) -> list[ColumnElement[bool]]:
    filters: list[ColumnElement[bool]] = []
    if kind is not None:
        filters.append(Document.kind == kind.value)
    if supplier_id is not None:
        filters.append(Document.supplier_id == supplier_id)
    if source is not None:
        filters.append(Document.source == source.value)
    return filters


@router.get("/documents", response_model=DocumentPage)
async def list_documents(  # noqa: PLR0913, PLR0917 -- list filters and pagination are the API contract
    session: Annotated[AsyncSession, Depends(tenant_session)],
    kind: DocumentKind | None = None,
    status: DocumentStatus | None = None,
    supplier_id: UUID | None = None,
    source: DocumentSource | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
    group: Annotated[list[DocumentGroup] | None, Query()] = None,
) -> DocumentPage:
    """List document metadata using RLS for tenant isolation."""

    filters = _filters(kind, supplier_id, source)
    if status is not None:
        filters.append(Document.status == status.value)
    if group:
        # Several groups read as one tab, e.g. needs_you, held and failed under "Needs you".
        predicates = _group_predicates()
        filters.append(or_(*(predicates[g] for g in group)))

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


# Declared before /documents/{document_id}, which would otherwise read "counts" as an id.
@router.get("/documents/counts", response_model=DocumentCounts)
async def count_documents(
    session: Annotated[AsyncSession, Depends(tenant_session)],
    kind: DocumentKind | None = None,
    supplier_id: UUID | None = None,
    source: DocumentSource | None = None,
) -> DocumentCounts:
    """Count documents per group for the inbox tabs and the journey sidebar, in one query."""

    predicates = _group_predicates()
    row = (
        await session.execute(
            select(
                func.count(),
                *(func.count().filter(predicates[group]) for group in DocumentGroup),
            )
            .select_from(Document)
            .where(*_filters(kind, supplier_id, source))
        )
    ).one()
    total, *per_group = (int(value) for value in row)
    return DocumentCounts(
        total=total,
        **{group.value: count for group, count in zip(DocumentGroup, per_group, strict=True)},
    )


def _stopped(document: Document) -> bool:
    """Whether a document's processing stopped: it failed, or a pipeline stage went dead.

    A held (quarantined) document is a safety decision for Check, and an extracted one
    finished, so neither is retried.
    """

    if document.status in (DocumentStatus.QUARANTINED.value, DocumentStatus.EXTRACTED.value):
        return False
    if document.status == DocumentStatus.FAILED.value:
        return True
    pipeline = document.meta.get("pipeline")
    return isinstance(pipeline, dict) and any(
        isinstance(stage, dict) and stage.get("status") in ("dead", "failed")
        for stage in pipeline.values()
    )


@router.post("/documents/{document_id}/retry", response_model=DocumentRead)
async def retry_document(
    document_id: UUID,
    session: Annotated[AsyncSession, Depends(tenant_session)],
    principal: Annotated[Principal, Depends(require(Permission.DOCUMENT_WRITE))],
) -> DocumentRead:
    """Run a stopped document's pipeline again from the start (#773).

    The review item its dead stage opened is dismissed as retried, the status re-enters
    received with an audit row, and a forced pipeline run enqueues the first stage.
    """

    document = await session.scalar(
        select(Document).where(Document.id == document_id).with_for_update()
    )
    if document is None:
        raise NotFound(f"Document {document_id} was not found")
    if not _stopped(document):
        raise Conflict(
            "Only a document whose processing stopped can be retried",
            type="document_not_retryable",
            title="Document is not stopped",
        )
    dead_reviews = await session.scalars(
        select(ReviewItem).where(
            ReviewItem.subject_type == "document",
            ReviewItem.subject_id == document.id,
            ReviewItem.status == ReviewStatus.OPEN.value,
            ReviewItem.reason.startswith("stage_dead:"),
        )
    )
    for item in dead_reviews.all():
        await resolve(session, item, DiscardAction(action="discard", reason="Retried"), principal)
    await set_status_and_audit(session, document, DocumentStatus.RECEIVED, "retry")
    await start_pipeline(session, document, force=True)
    return DocumentRead.model_validate(document)


@router.patch("/documents/{document_id}", response_model=DocumentRead)
async def change_document_kind(
    document_id: UUID,
    body: DocumentKindChange,
    session: Annotated[AsyncSession, Depends(tenant_session)],
    principal: Annotated[Principal, Depends(require(Permission.DOCUMENT_WRITE))],
) -> DocumentRead:
    """Change what a document is; the buyer's kind then wins over the classifier (#784).

    Before classification the choice is only recorded. A classified document, or one
    stopped in review or failure, reads again from classify (completed parse, sender check
    and embed are kept) and its open extraction questions are dismissed. A held, extracted
    or imported document keeps its kind: its safety decision or ledger rows came from the
    old one. A document with a stage running waits for it.
    """

    document = await session.scalar(
        select(Document).where(Document.id == document_id).with_for_update()
    )
    if document is None:
        raise NotFound(f"Document {document_id} was not found")
    if document.mime not in KIND_MIMES.get(body.kind, frozenset()):
        raise AppError(
            f"A {document.mime} file cannot be a {body.kind.value}",
            status=422,
            type="kind_mime_mismatch",
            title="File type does not fit the chosen kind",
        )
    imported = exists().where(ImportRun.document_id == document.id)
    if document.status in (
        DocumentStatus.QUARANTINED.value,
        DocumentStatus.EXTRACTED.value,
    ) or await session.scalar(select(imported)):
        raise Conflict(
            "A held, read or imported document keeps its kind",
            type="document_kind_locked",
            title="Kind cannot change",
        )
    running = exists().where(
        Job.status == "running", Job.payload["document_id"].astext == str(document.id)
    )
    if await session.scalar(select(running)):
        raise Conflict(
            "A step is running on this document; change its kind once it finishes",
            type="document_busy",
            title="Document is busy",
        )

    before = snapshot(document)
    document.kind = body.kind.value
    document.meta = {**document.meta, "kind_source": "user"}
    if document.status not in (DocumentStatus.RECEIVED.value, DocumentStatus.PARSED.value):
        open_questions = await session.scalars(
            select(ReviewItem).where(
                ReviewItem.subject_type == "document",
                ReviewItem.subject_id == document.id,
                ReviewItem.status == ReviewStatus.OPEN.value,
                ReviewItem.kind == ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
            )
        )
        for item in open_questions.all():
            await resolve(
                session, item, DiscardAction(action="discard", reason="Kind changed"), principal
            )
        pipeline = document.meta.get("pipeline")
        parse = pipeline.get("parse") if isinstance(pipeline, dict) else None
        parsed = document.status == DocumentStatus.CLASSIFIED.value or (
            isinstance(parse, dict) and parse.get("status") == "completed"
        )
        await set_status_and_audit(
            session,
            document,
            DocumentStatus.PARSED if parsed else DocumentStatus.RECEIVED,
            "kind_changed",
            actor=principal,
        )
        await start_pipeline(session, document, force=True, keep=("parse", "sender_check", "embed"))
    await audit(
        session,
        action="document.kind",
        entity_type="document",
        entity_id=document.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(document)),
        actor=principal,
    )
    return DocumentRead.model_validate(document)


@router.get("/documents/{document_id}/original", response_model=DocumentOriginal)
async def open_document_original(
    document_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> DocumentOriginal:
    """A five-minute presigned link to the stored file, shown inline in a new tab (#784).

    Only a key under this tenant's own storage prefix is signed. A file removed by
    retention is gone (410); a file missing from storage is not found.
    """

    document = await session.scalar(select(Document).where(Document.id == document_id))
    if document is None:
        raise NotFound("Document not found")
    if document.raw_deleted_at is not None:
        raise AppError(
            "The original file was removed by retention",
            status=410,
            type="document_original_removed",
            title="Original removed",
        )
    tenant = principal.tenant_id
    if not document.storage_key.startswith((f"t/{tenant}/", f"tenants/{tenant}/")) or (
        await run_in_threadpool(storage.head, document.storage_key) is None
    ):
        raise NotFound("The original file was not found")
    url = await run_in_threadpool(
        storage.presign_get, document.storage_key, ORIGINAL_LINK_SECONDS, "inline"
    )
    return DocumentOriginal(
        url=url, expires_at=datetime.now(UTC) + timedelta(seconds=ORIGINAL_LINK_SECONDS)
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
    """Return a tabular document's detected columns, three sample rows and its data row count."""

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
    # Read every row the way an import will, so "Start import · 1,204 rows" matches its run.
    row_count = await run_in_threadpool(lambda: sum(1 for _ in parsed.rows()))
    return DocumentColumnsRead(
        columns=parsed.columns, sample=parsed.sample[:3], row_count=row_count
    )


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
