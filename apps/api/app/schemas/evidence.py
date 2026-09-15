"""Typed evidence API schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.evidence import EvidenceRole, EvidenceSourceType
from app.services.evidence import EvidenceItem


class EvidenceOut(BaseModel):
    """One persisted evidence row."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    source_type: EvidenceSourceType
    source_id: UUID
    quoted_text: str
    page: int | None
    span: dict[str, int] | None
    document_id: UUID | None
    created_at: datetime
    updated_at: datetime


class EvidenceItemOut(BaseModel):
    """One evidence item as it appears inside a subject's ordered chain."""

    evidence_id: UUID
    role: EvidenceRole
    source_type: EvidenceSourceType
    source_id: UUID
    quoted_text: str
    page: int | None
    document_id: UUID | None
    source_summary: dict[str, object]

    @classmethod
    def from_item(cls, item: EvidenceItem) -> "EvidenceItemOut":
        """Build the API shape from a service-layer :class:`EvidenceItem`."""

        return cls(
            evidence_id=item.evidence_id,
            role=item.role,
            source_type=item.source_type,
            source_id=item.source_id,
            quoted_text=item.quoted_text,
            page=item.page,
            document_id=item.document_id,
            source_summary=item.source_summary,
        )


__all__ = ["EvidenceItemOut", "EvidenceOut"]
