"""Evidence facts and the links that attach them to a subject with a role."""

from enum import StrEnum
from typing import Self
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, uuid7


class EvidenceSourceType(StrEnum):
    """The source row kind a piece of evidence quotes."""

    PRICE_OBSERVATION = "price_observation"
    QUOTE_LINE = "quote_line"
    INVOICE_LINE = "invoice_line"
    CONTRACT_CONSTRAINT = "contract_constraint"
    DOCUMENT_CHUNK = "document_chunk"
    NEGOTIATION_MESSAGE = "negotiation_message"
    DOCUMENT = "document"


class EvidenceSubjectType(StrEnum):
    """The kind of thing an evidence link attaches evidence to.

    ``claim`` is not a table: it is an entry inside ``negotiation_message.claims``
    jsonb, identified by a uuid in that array. ``subject_id`` therefore carries
    no foreign key -- the subject set is heterogeneous on purpose.
    """

    OPPORTUNITY = "opportunity"
    CLAIM = "claim"
    SAVINGS_EVENT = "savings_event"
    NEGOTIATION_MESSAGE = "negotiation_message"


class EvidenceRole(StrEnum):
    """The role one piece of evidence plays in a chain.

    Declaration order is the chain order the plan calls for -- baseline, quote,
    contract, assumption, calc, then a savings event's acceptance and
    realization (#610) -- and ``services/evidence.py`` sorts on it
    directly via this enum's member order.
    """

    BASELINE = "baseline"
    QUOTE = "quote"
    CONTRACT = "contract"
    ASSUMPTION = "assumption"
    CALC = "calc"
    ACCEPTANCE = "acceptance"
    REALIZATION = "realization"


class Evidence(TenantMixin, TimestampMixin, Base):
    """One quoted span from exactly one source row.

    Evidence never computes or stores a derived number: ``quoted_text`` is
    copied verbatim from the source, and a ``calc`` role evidence row quotes
    text produced by ``app/rules/`` (issue 240), never by a model.
    """

    __tablename__ = "evidence"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[UUID] = mapped_column(nullable=False)
    quoted_text: Mapped[str] = mapped_column(Text, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    span: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    document_id: Mapped[UUID | None] = mapped_column(ForeignKey("document.id"), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "source_type IN ('price_observation', 'quote_line', 'invoice_line', "
            "'contract_constraint', 'document_chunk', 'negotiation_message', 'document')",
            name="valid_source_type",
        ),
        CheckConstraint("page IS NULL OR page > 0", name="page_positive"),
        CheckConstraint("length(btrim(quoted_text)) > 0", name="quoted_text_not_blank"),
        Index("ix_evidence_tenant_source", "tenant_id", "source_type", "source_id"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors all persisted evidence fields
        cls,
        *,
        tenant_id: UUID,
        source_type: EvidenceSourceType | str,
        source_id: UUID,
        quoted_text: str,
        page: int | None = None,
        span: dict[str, object] | None = None,
        document_id: UUID | None = None,
    ) -> Self:
        """Build one evidence row with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            source_type=(
                source_type.value if isinstance(source_type, EvidenceSourceType) else source_type
            ),
            source_id=source_id,
            quoted_text=quoted_text,
            page=page,
            span=span,
            document_id=document_id,
        )


class EvidenceLink(TenantMixin, TimestampMixin, Base):
    """One attachment of an evidence row to a subject, in a named role."""

    __tablename__ = "evidence_link"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenant.id"), index=True, nullable=False)
    subject_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_id: Mapped[UUID] = mapped_column(nullable=False)
    evidence_id: Mapped[UUID] = mapped_column(
        ForeignKey("evidence.id", ondelete="RESTRICT"), nullable=False
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    __table_args__ = (
        CheckConstraint(
            "subject_type IN ('opportunity', 'claim', 'savings_event', 'negotiation_message')",
            name="valid_subject_type",
        ),
        CheckConstraint(
            "role IN ('baseline', 'quote', 'contract', 'assumption', 'calc', "
            "'acceptance', 'realization')",
            name="valid_role",
        ),
        UniqueConstraint(
            "tenant_id",
            "subject_type",
            "subject_id",
            "evidence_id",
            "role",
            name="uq_evidence_link_subject_evidence_role",
        ),
        Index("ix_evidence_link_tenant_subject", "tenant_id", "subject_type", "subject_id"),
    )

    @classmethod
    def new(  # noqa: PLR0913 -- constructor mirrors all persisted evidence-link fields
        cls,
        *,
        tenant_id: UUID,
        subject_type: EvidenceSubjectType | str,
        subject_id: UUID,
        evidence_id: UUID,
        role: EvidenceRole | str,
        ordinal: int = 0,
    ) -> Self:
        """Build one evidence link with an application-generated UUID."""

        return cls(
            id=uuid7(),
            tenant_id=tenant_id,
            subject_type=(
                subject_type.value
                if isinstance(subject_type, EvidenceSubjectType)
                else subject_type
            ),
            subject_id=subject_id,
            evidence_id=evidence_id,
            role=role.value if isinstance(role, EvidenceRole) else role,
            ordinal=ordinal,
        )


__all__ = [
    "Evidence",
    "EvidenceLink",
    "EvidenceRole",
    "EvidenceSourceType",
    "EvidenceSubjectType",
]
