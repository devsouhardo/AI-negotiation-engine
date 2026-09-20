"""Create evidence, link it to a subject, and assemble an ordered chain.

Every later issue in E11 and E12 writes through this module: it is the only
place a numeric fact acquires an evidence id. Numbers in ``source_summary``
are always copied verbatim from the source row as ``Decimal`` -- this module
never computes or recomputes a number.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import TypedDict, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import NotFound, ValidationFailed
from app.models.contract import Contract, ContractConstraint
from app.models.document import DocumentChunk
from app.models.evidence import (
    Evidence,
    EvidenceLink,
    EvidenceRole,
    EvidenceSourceType,
    EvidenceSubjectType,
)
from app.models.invoice import Invoice, InvoiceLine
from app.models.price_observation import PriceObservation
from app.models.quote import QuoteLine
from app.services.audit import Actor, audit, snapshot

__all__ = [
    "EvidenceItem",
    "Span",
    "build_chain",
    "create",
    "link",
    "sort_chain",
]


class Span(TypedDict):
    """Character offsets into the source page text a quote was taken from."""

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class EvidenceItem:
    """One evidence row as it appears inside a subject's ordered chain."""

    evidence_id: UUID
    role: EvidenceRole
    source_type: EvidenceSourceType
    source_id: UUID
    quoted_text: str
    page: int | None
    document_id: UUID | None
    source_summary: dict[str, object]
    ordinal: int
    created_at: datetime


# The source types whose row carries (directly or through its parent) a
# document reference that a caller-supplied document_id can be checked
# against. price_observation has no document link at all, so any document_id
# given for it would always mismatch; the create() validation is therefore
# only meaningful for these four.
_DOCUMENT_LINKED_SOURCE_TYPES = frozenset(
    {
        EvidenceSourceType.QUOTE_LINE,
        EvidenceSourceType.INVOICE_LINE,
        EvidenceSourceType.CONTRACT_CONSTRAINT,
        EvidenceSourceType.DOCUMENT_CHUNK,
    }
)

_ROLE_ORDER: dict[EvidenceRole, int] = {role: index for index, role in enumerate(EvidenceRole)}


def _coerce_source_type(source_type: EvidenceSourceType | str) -> EvidenceSourceType:
    if isinstance(source_type, EvidenceSourceType):
        return source_type
    return EvidenceSourceType(source_type)


def _coerce_subject_type(subject_type: EvidenceSubjectType | str) -> EvidenceSubjectType:
    if isinstance(subject_type, EvidenceSubjectType):
        return subject_type
    return EvidenceSubjectType(subject_type)


def _coerce_role(role: EvidenceRole | str) -> EvidenceRole:
    if isinstance(role, EvidenceRole):
        return role
    return EvidenceRole(role)


async def _load_source(
    session: AsyncSession, source_type: EvidenceSourceType, source_id: UUID
) -> object:
    row: object | None
    if source_type is EvidenceSourceType.PRICE_OBSERVATION:
        row = await session.get(PriceObservation, source_id)
    elif source_type is EvidenceSourceType.QUOTE_LINE:
        row = await session.get(QuoteLine, source_id)
    elif source_type is EvidenceSourceType.INVOICE_LINE:
        row = await session.get(InvoiceLine, source_id)
    elif source_type is EvidenceSourceType.CONTRACT_CONSTRAINT:
        row = await session.get(ContractConstraint, source_id)
    else:
        row = await session.get(DocumentChunk, source_id)
    if row is None:
        raise NotFound(
            f"{source_type.value} {source_id} was not found",
            type="evidence_source_not_found",
            title="Evidence source not found",
        )
    return row


async def _source_document_id(
    session: AsyncSession, source_type: EvidenceSourceType, source_row: object
) -> UUID | None:
    """The document a source row points at, or None when it has no such pointer."""

    if source_type is EvidenceSourceType.QUOTE_LINE:
        return cast("QuoteLine", source_row).evidence_document_id
    if source_type is EvidenceSourceType.DOCUMENT_CHUNK:
        return cast("DocumentChunk", source_row).document_id
    if source_type is EvidenceSourceType.INVOICE_LINE:
        invoice_line = cast("InvoiceLine", source_row)
        invoice = await session.get(Invoice, invoice_line.invoice_id)
        return invoice.document_id if invoice is not None else None
    if source_type is EvidenceSourceType.CONTRACT_CONSTRAINT:
        constraint = cast("ContractConstraint", source_row)
        contract = await session.get(Contract, constraint.contract_id)
        return contract.document_id if contract is not None else None
    return None


def _source_summary(source_type: EvidenceSourceType, source_row: object) -> dict[str, object]:
    """A small typed dict of the source row's own fields, copied verbatim."""

    if source_type is EvidenceSourceType.PRICE_OBSERVATION:
        observation = cast("PriceObservation", source_row)
        return {
            "supplier_id": observation.supplier_id,
            "observed_at": observation.observed_at,
            "quoted_price": observation.quoted_price,
            "currency": observation.currency,
            "normalized_unit_price": observation.normalized_unit_price,
        }
    if source_type is EvidenceSourceType.CONTRACT_CONSTRAINT:
        constraint = cast("ContractConstraint", source_row)
        return {
            "kind": constraint.kind,
            "clause_text": constraint.clause_text,
            "page": constraint.page,
        }
    if source_type is EvidenceSourceType.QUOTE_LINE:
        quote_line = cast("QuoteLine", source_row)
        return {
            "supplier_quote_id": quote_line.supplier_quote_id,
            "quoted_price": quote_line.quoted_price,
            "normalized_unit_price": quote_line.normalized_unit_price,
            "currency": quote_line.currency,
            "tax_included": quote_line.tax_included,
            "incoterm": quote_line.incoterm,
        }
    if source_type is EvidenceSourceType.INVOICE_LINE:
        invoice_line = cast("InvoiceLine", source_row)
        return {
            "invoice_id": invoice_line.invoice_id,
            "description": invoice_line.description,
            "quantity": invoice_line.quantity,
            "unit": invoice_line.unit,
            "unit_price": invoice_line.unit_price,
        }
    chunk = cast("DocumentChunk", source_row)
    return {
        "document_id": chunk.document_id,
        "page": chunk.page,
        "ordinal": chunk.ordinal,
        "char_start": chunk.char_start,
        "char_end": chunk.char_end,
    }


async def create(  # noqa: PLR0913 -- public service signature is the create() contract
    session: AsyncSession,
    *,
    source_type: EvidenceSourceType | str,
    source_id: UUID,
    quoted_text: str,
    page: int | None = None,
    span: Span | None = None,
    document_id: UUID | None = None,
    actor: Actor | None = None,
) -> Evidence:
    """Record one evidence row, quoting a real, tenant-visible source row.

    Loads the source through the caller's already tenant-scoped session:
    a row that does not exist in this tenant looks exactly like a row that
    does not exist at all, by design of row-level security.
    """

    if not quoted_text.strip():
        raise ValidationFailed(
            "quoted_text must not be empty",
            type="validation_error",
            title="Validation error",
        )

    resolved_type = _coerce_source_type(source_type)
    source_row = await _load_source(session, resolved_type, source_id)

    if document_id is not None and resolved_type in _DOCUMENT_LINKED_SOURCE_TYPES:
        expected_document_id = await _source_document_id(session, resolved_type, source_row)
        if expected_document_id != document_id:
            raise ValidationFailed(
                "document_id does not match the source row's document",
                type="document_mismatch",
                title="Document mismatch",
            )

    evidence = Evidence.new(
        tenant_id=cast("UUID", source_row.tenant_id),  # type: ignore[attr-defined]
        source_type=resolved_type,
        source_id=source_id,
        quoted_text=quoted_text,
        page=page,
        span=dict(span) if span is not None else None,
        document_id=document_id,
    )
    session.add(evidence)
    await session.flush()
    await audit(
        session,
        action="evidence.create",
        entity_type="evidence",
        entity_id=evidence.id,
        after=cast("dict[str, object]", snapshot(evidence)),
        actor=actor,
    )
    return evidence


async def _existing_link(
    session: AsyncSession,
    *,
    subject_type: EvidenceSubjectType,
    subject_id: UUID,
    evidence_id: UUID,
    role: EvidenceRole,
) -> EvidenceLink | None:
    return cast(
        "EvidenceLink | None",
        await session.scalar(
            select(EvidenceLink).where(
                EvidenceLink.subject_type == subject_type.value,
                EvidenceLink.subject_id == subject_id,
                EvidenceLink.evidence_id == evidence_id,
                EvidenceLink.role == role.value,
            )
        ),
    )


async def link(  # noqa: PLR0913 -- public service signature is the link() contract
    session: AsyncSession,
    *,
    subject_type: EvidenceSubjectType | str,
    subject_id: UUID,
    evidence_id: UUID,
    role: EvidenceRole | str,
    ordinal: int = 0,
    actor: Actor | None = None,
) -> EvidenceLink:
    """Attach an evidence row to a subject in a role, idempotently.

    A second call with the same (tenant, subject_type, subject_id,
    evidence_id, role) tuple returns the existing row rather than duplicating
    it, matching the table's unique constraint.
    """

    resolved_subject_type = _coerce_subject_type(subject_type)
    resolved_role = _coerce_role(role)

    evidence = await session.get(Evidence, evidence_id)
    if evidence is None:
        raise NotFound(
            f"Evidence {evidence_id} was not found",
            type="evidence_not_found",
            title="Evidence not found",
        )

    existing = await _existing_link(
        session,
        subject_type=resolved_subject_type,
        subject_id=subject_id,
        evidence_id=evidence_id,
        role=resolved_role,
    )
    if existing is not None:
        return existing

    link_row = EvidenceLink.new(
        tenant_id=evidence.tenant_id,
        subject_type=resolved_subject_type,
        subject_id=subject_id,
        evidence_id=evidence_id,
        role=resolved_role,
        ordinal=ordinal,
    )
    try:
        async with session.begin_nested():
            session.add(link_row)
            await session.flush()
    except IntegrityError:
        existing = await _existing_link(
            session,
            subject_type=resolved_subject_type,
            subject_id=subject_id,
            evidence_id=evidence_id,
            role=resolved_role,
        )
        if existing is not None:
            return existing
        raise
    await audit(
        session,
        action="evidence.link",
        entity_type="evidence_link",
        entity_id=link_row.id,
        after=cast("dict[str, object]", snapshot(link_row)),
        actor=actor,
    )
    return link_row


def _sort_key(item: EvidenceItem) -> tuple[int, int, datetime]:
    return (_ROLE_ORDER[item.role], item.ordinal, item.created_at)


def sort_chain(items: Iterable[EvidenceItem]) -> list[EvidenceItem]:
    """Order items baseline, quote, contract, assumption, calc; ties by ordinal then created_at."""

    return sorted(items, key=_sort_key)


async def build_chain(
    session: AsyncSession, subject_type: EvidenceSubjectType | str, subject_id: UUID
) -> list[EvidenceItem]:
    """Return the ordered evidence chain for one subject.

    An unknown subject id returns an empty list: subject ids are not foreign
    keys, so "no rows" and "wrong id" look identical, by design.
    """

    resolved_subject_type = _coerce_subject_type(subject_type)
    rows = (
        await session.execute(
            select(EvidenceLink, Evidence)
            .join(Evidence, EvidenceLink.evidence_id == Evidence.id)
            .where(
                EvidenceLink.subject_type == resolved_subject_type.value,
                EvidenceLink.subject_id == subject_id,
            )
        )
    ).all()

    items: list[EvidenceItem] = []
    for link_row, evidence_row in rows:
        source_type = EvidenceSourceType(evidence_row.source_type)
        source_row = await _load_source(session, source_type, evidence_row.source_id)
        items.append(
            EvidenceItem(
                evidence_id=evidence_row.id,
                role=EvidenceRole(link_row.role),
                source_type=source_type,
                source_id=evidence_row.source_id,
                quoted_text=evidence_row.quoted_text,
                page=evidence_row.page,
                document_id=evidence_row.document_id,
                source_summary=_source_summary(source_type, source_row),
                ordinal=link_row.ordinal,
                created_at=link_row.created_at,
            )
        )
    return sort_chain(items)
