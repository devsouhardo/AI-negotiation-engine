"""Stored source documents and their searchable text chunks."""

import hashlib
from collections.abc import Callable, Sequence
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Self, cast
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.engine.default import DefaultExecutionContext
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import UserDefinedType

from app.db.base import Base, TenantMixin, TimestampMixin

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.services.audit import Actor


# Spreadsheets import through the mapping screen and import_tabular, not the
# embed/extract stages.
TABULAR_MIMES = frozenset(
    {
        "text/csv",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
    }
)


class DocumentSource(StrEnum):
    """System that first received a document."""

    UPLOAD = "upload"
    EMAIL = "email"
    GRAPH = "graph"
    GMAIL = "gmail"
    CSV = "csv"


class DocumentKind(StrEnum):
    """Business classification assigned to a document."""

    QUOTE = "quote"
    INVOICE = "invoice"
    CONTRACT = "contract"
    PO = "po"
    EMAIL = "email"
    OTHER = "other"
    UNKNOWN = "unknown"
    # Set only by a person at upload (#772); the classifier never proposes it.
    ITEM_LIST = "item_list"


_PDF = "application/pdf"
# The file types a buyer may label with each kind, at upload (#772) or later (#784). An .eml
# is split into its attachments, so it is never labelled.
KIND_MIMES: dict[DocumentKind, frozenset[str]] = {
    DocumentKind.QUOTE: frozenset({_PDF}),
    DocumentKind.CONTRACT: frozenset({_PDF}),
    DocumentKind.INVOICE: frozenset({_PDF}) | TABULAR_MIMES,
    DocumentKind.PO: TABULAR_MIMES,
    DocumentKind.ITEM_LIST: TABULAR_MIMES,
}


class DocumentStatus(StrEnum):
    """Pipeline state for a document."""

    RECEIVED = "received"
    PARSED = "parsed"
    CLASSIFIED = "classified"
    EXTRACTED = "extracted"
    REVIEW = "review"
    QUARANTINED = "quarantined"
    FAILED = "failed"


class SupplierMatch(StrEnum):
    """How a document's supplier was decided, kept as ``meta.supplier_match`` when set (#784)."""

    SENDER_DOMAIN = "sender_domain"
    # The supplier the file itself names (an extracted quote or invoice's supplier name).
    FILE = "file"
    BUYER = "buyer"


class EmbeddingVector(UserDefinedType[list[float] | None]):
    """A PostgreSQL pgvector value with a fixed dimension."""

    cache_ok = True

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **_: object) -> str:
        return f"vector({self.dimensions})"

    def _to_database(self, value: object) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            values = value.strip().strip("[]").split(",")
            if len(values) == 1 and not values[0].strip():
                values = []
            normalized = [float(item.strip()) for item in values]
        elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
            normalized = [float(item) for item in value]
        else:
            raise TypeError("embedding must be a sequence of numbers")
        if len(normalized) != self.dimensions:
            raise ValueError(f"embedding must contain exactly {self.dimensions} dimensions")
        return "[" + ",".join(str(item) for item in normalized) + "]"

    def bind_processor(self, dialect: object) -> Callable[[object], str | None]:
        del dialect
        return self._to_database

    def result_processor(
        self, dialect: object, coltype: object
    ) -> Callable[[object], list[float] | None]:
        del dialect, coltype

        def parse(value: object) -> list[float] | None:
            if value is None:
                return None
            if isinstance(value, str):
                stripped = value.strip().strip("[]")
                return [] if not stripped else [float(item) for item in stripped.split(",")]
            if isinstance(value, Sequence):
                return [float(item) for item in value]
            raise TypeError("unexpected pgvector result")

        return parse


class Document(TimestampMixin, TenantMixin, Base):
    """Metadata for one object in external storage."""

    __tablename__ = "document"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str | None] = mapped_column(Text)
    mime: Mapped[str | None] = mapped_column(Text)
    size: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False, default=DocumentSource.UPLOAD)
    supplier_id: Mapped[UUID | None] = mapped_column(ForeignKey("supplier.id"), nullable=True)
    kind: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=DocumentKind.UNKNOWN,
        server_default=DocumentKind.UNKNOWN.value,
    )
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=DocumentStatus.RECEIVED,
        server_default=DocumentStatus.RECEIVED.value,
    )
    sender_status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="unchecked",
        server_default="unchecked",
    )
    parent_document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("document.id", ondelete="SET NULL"), nullable=True
    )
    message_id: Mapped[str | None] = mapped_column(Text)
    raw_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    meta: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )

    parent: Mapped["Document | None"] = relationship(
        back_populates="children", remote_side="Document.id"
    )
    children: Mapped[list["Document"]] = relationship(back_populates="parent")
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "sha256", name="uq_document_tenant_sha256"),
        CheckConstraint(
            "source IN ('upload', 'email', 'graph', 'gmail', 'csv')", name="valid_source"
        ),
        CheckConstraint(
            "kind IN ('quote', 'invoice', 'contract', 'po', 'email', 'other', 'unknown', "
            "'item_list')",
            name="valid_kind",
        ),
        CheckConstraint(
            "status IN ("
            "'received', 'parsed', 'classified', 'extracted', 'review', "
            "'quarantined', 'failed'"
            ")",
            name="valid_status",
        ),
        CheckConstraint(
            "sender_status IN ('unchecked', 'verified', 'unknown', 'mismatch')",
            name="valid_sender_status",
        ),
        Index("ix_document_tenant_status", "tenant_id", "status"),
        Index("ix_document_tenant_sender_status", "tenant_id", "sender_status"),
        Index("ix_document_tenant_kind", "tenant_id", "kind"),
        Index("ix_document_tenant_supplier", "tenant_id", "supplier_id"),
        Index(
            "document_tenant_message_id_key",
            "tenant_id",
            "message_id",
            unique=True,
            postgresql_where=text("message_id IS NOT NULL"),
        ),
    )

    @classmethod
    def new(cls, tenant_id: UUID, **values: object) -> Self:
        """Build a received document with a generated application id."""

        return cls(tenant_id=tenant_id, **values)


def _text_sha256_default(context: DefaultExecutionContext) -> str:
    text_value = cast("str", context.get_current_parameters()["text"])  # type: ignore[no-untyped-call]
    return hashlib.sha256(text_value.encode("utf-8")).hexdigest()


class DocumentChunk(TimestampMixin, TenantMixin, Base):
    """One searchable text span and its optional embedding."""

    __tablename__ = "document_chunk"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("document.id", ondelete="CASCADE"), nullable=False
    )
    page: Mapped[int | None] = mapped_column(Integer)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_sha256: Mapped[str] = mapped_column(Text, nullable=False, default=_text_sha256_default)
    embedding: Mapped[list[float] | None] = mapped_column(EmbeddingVector(1024))
    tsv: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple', text)", persisted=True),
        nullable=False,
    )

    document: Mapped[Document] = relationship(back_populates="chunks")

    __table_args__ = (
        UniqueConstraint("document_id", "ordinal", name="uq_document_chunk_document_ordinal"),
        Index(
            "ix_document_chunk_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_document_chunk_tsv_gin", "tsv", postgresql_using="gin"),
    )


_LINEAR_STATUSES = (
    DocumentStatus.RECEIVED,
    DocumentStatus.PARSED,
    DocumentStatus.CLASSIFIED,
    DocumentStatus.EXTRACTED,
)
_OPEN_TRANSITION_STATUSES = {
    DocumentStatus.REVIEW,
    DocumentStatus.QUARANTINED,
    DocumentStatus.FAILED,
}


# Not exported in __all__ on purpose: persistence callers must go through
# set_status_and_audit below so a status transition can never skip its audit
# row. This bare function exists only for the deterministic state-machine
# tests, which import it directly by module path.
def set_status(
    document: Document,
    new: DocumentStatus | str,
    reason: str | None = None,
) -> Document:
    """Apply one legal pipeline transition and retain an optional reason.

    The linear pipeline can only move forward one stage at a time.  Review,
    quarantine, and failure are deliberate exits available from every state.
    Persistence callers should add the matching ``document.status`` audit row
    in the same transaction.
    """

    current = DocumentStatus(document.status)
    target = DocumentStatus(new)
    if target in _OPEN_TRANSITION_STATUSES:
        document.status = target.value
    elif current == DocumentStatus.QUARANTINED and target == DocumentStatus.RECEIVED:
        # Deliberate re-entry transition when quarantined document is resolved
        document.status = target.value
    elif (
        current in (DocumentStatus.FAILED, DocumentStatus.REVIEW)
        and target == DocumentStatus.RECEIVED
    ):
        # Deliberate re-entry when a stopped document is retried (POST /documents/{id}/retry).
        document.status = target.value
    elif (
        current in (DocumentStatus.CLASSIFIED, DocumentStatus.REVIEW, DocumentStatus.FAILED)
        and target == DocumentStatus.PARSED
    ):
        # Deliberate re-entry when a buyer changes the kind (PATCH /documents/{id}): read
        # again from classify. Never from extracted: its ledger rows came from the old kind.
        document.status = target.value
    elif target in _LINEAR_STATUSES:
        if current not in _LINEAR_STATUSES:
            raise ValueError(f"cannot transition {current.value} backwards to {target.value}")
        current_index = _LINEAR_STATUSES.index(current)
        target_index = _LINEAR_STATUSES.index(target)
        if target_index <= current_index:
            raise ValueError(f"cannot transition {current.value} backwards to {target.value}")
        if target_index != current_index + 1:
            raise ValueError(f"cannot skip from {current.value} to {target.value}")
        document.status = target.value
    elif target != current:
        raise ValueError(f"invalid document status transition to {target.value}")

    if reason is not None:
        document.meta = {**document.meta, "status_reason": reason}
    return document


async def set_status_and_audit(
    session: "AsyncSession",
    document: Document,
    new: DocumentStatus | str,
    reason: str | None = None,
    actor: "Actor | None" = None,
) -> Document:
    """Apply a transition and append its ``document.status`` audit row.

    The synchronous :func:`set_status` is useful in deterministic unit tests;
    persistence callers use this wrapper so the mutation and audit record share
    one transaction.
    """

    from app.services.audit import audit, snapshot  # noqa: PLC0415

    before = cast("dict[str, object]", snapshot(document))
    set_status(document, new, reason)
    await audit(
        session,
        action="document.status",
        entity_type="document",
        entity_id=document.id,
        before=before,
        after=cast("dict[str, object]", snapshot(document)),
        actor=actor,
    )
    return document


__all__ = [
    "KIND_MIMES",
    "Document",
    "DocumentChunk",
    "DocumentKind",
    "DocumentSource",
    "DocumentStatus",
    "EmbeddingVector",
    "SupplierMatch",
    "set_status_and_audit",
]
