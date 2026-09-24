"""Request and response schemas for direct object-storage uploads."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.document import DocumentKind, DocumentSource


class UploadRequest(BaseModel):
    """Metadata used to prepare one presigned browser upload."""

    filename: str
    mime: str
    size: int = Field(gt=0)


class UploadResponse(BaseModel):
    """The URL and tenant-scoped key for a prepared upload."""

    upload_url: str
    storage_key: str
    expires_at: datetime


class DocumentCreate(BaseModel):
    """Metadata used to finalize an object already present in storage."""

    model_config = ConfigDict(extra="forbid")

    storage_key: str
    filename: str
    source: DocumentSource = DocumentSource.UPLOAD
    supplier_id: UUID | None = None
    kind: DocumentKind | None = None


__all__ = ["DocumentCreate", "UploadRequest", "UploadResponse"]
