"""Create evidence, link it to a subject, and assemble an ordered chain.

Every later issue in E11 and E12 writes through this module: it is the only
place a numeric fact acquires an evidence id. Numbers in ``source_summary``
are always copied verbatim from the source row as ``Decimal`` -- this module
never computes or recomputes a number.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import TypedDict, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import NotFound, ValidationFailed
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.document import Document, DocumentChunk
from app.models.evidence import (
    Evidence,
    EvidenceLink,
    EvidenceRole,
    EvidenceSourceType,
    EvidenceSubjectType,
)
from app.models.invoice import Invoice, InvoiceLine
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.price_observation import PriceObservation
from app.models.quote import QuoteLine, SupplierQuote
from app.models.supplier import Supplier
from app.services.audit import Actor, audit, snapshot

__all__ = [
    "EvidenceItem",
    "Excluded",
    "MessageEvidence",
    "Span",
    "build_chain",
    "build_for_message",
    "create",
    "link",
    "price_from_summary",
    "sort_chain",
]

_REASON_SUPPLIER_DO_NOT_CITE = "supplier_do_not_cite"
_REASON_CONTRACT_CONFIDENTIALITY = "contract_confidentiality"
_REASON_DERIVED_FROM_CONFIDENTIAL = "derived_from_confidential"
_PRICE_FIELDS = ("normalized_unit_price", "unit_price", "quoted_price")


def price_from_summary(source_summary: Mapping[str, object]) -> Decimal | None:
    """The first populated Decimal price field in a source summary, in priority order.

    Only ever returns a value that was already a genuine ``Decimal`` on the
    source row -- never a string or other JSON-native type coerced into one --
    so a caller that embeds this number in a model prompt or a trusted UI
    surface can never be handed anything but a verbatim database number.
    """

    for key in _PRICE_FIELDS:
        value = source_summary.get(key)
        if isinstance(value, Decimal):
            return value
    return None


def _contract_numeric_fields(constraint: ContractConstraint) -> dict[str, object]:
    """A validated Decimal fact from a constraint's typed ``value``, if any.

    ``value`` is arbitrary JSONB, schema-checked at write time
    (``app/schemas/contract.py``) but never re-validated here: this only
    accepts a field that parses cleanly as a plain ``Decimal`` and discards
    everything else, so a malformed or unexpected ``value`` never smuggles
    free text into what is supposed to be a numeric-only fact.
    """

    if constraint.kind != ConstraintKind.PRICE_ADJUSTMENT.value:
        return {}
    cap_pct = constraint.value.get("cap_pct")
    if cap_pct is None:
        return {}
    try:
        return {"cap_pct": Decimal(str(cap_pct))}
    except InvalidOperation:
        return {}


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
# only meaningful for these.
_DOCUMENT_LINKED_SOURCE_TYPES = frozenset(
    {
        EvidenceSourceType.QUOTE_LINE,
        EvidenceSourceType.INVOICE_LINE,
        EvidenceSourceType.CONTRACT_CONSTRAINT,
        EvidenceSourceType.DOCUMENT_CHUNK,
        EvidenceSourceType.NEGOTIATION_MESSAGE,
        EvidenceSourceType.DOCUMENT,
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
    elif source_type is EvidenceSourceType.NEGOTIATION_MESSAGE:
        row = await session.get(NegotiationMessage, source_id)
    elif source_type is EvidenceSourceType.DOCUMENT:
        row = await session.get(Document, source_id)
    else:
        row = await session.get(DocumentChunk, source_id)
    if row is None:
        raise NotFound(
            f"{source_type.value} {source_id} was not found",
            type="evidence_source_not_found",
            title="Evidence source not found",
        )
    return row


async def _source_document_id(  # noqa: PLR0911 -- one return per source type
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
    if source_type is EvidenceSourceType.NEGOTIATION_MESSAGE:
        return cast("NegotiationMessage", source_row).document_id
    if source_type is EvidenceSourceType.DOCUMENT:
        return cast("Document", source_row).id
    return None


def _source_summary(  # noqa: PLR0911 -- one return per source type
    source_type: EvidenceSourceType, source_row: object
) -> dict[str, object]:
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
            **_contract_numeric_fields(constraint),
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
    if source_type is EvidenceSourceType.NEGOTIATION_MESSAGE:
        message = cast("NegotiationMessage", source_row)
        return {
            "negotiation_id": message.negotiation_id,
            "direction": message.direction,
            "message_id": message.message_id,
            "sent_at": message.sent_at,
            "created_at": message.created_at,
        }
    if source_type is EvidenceSourceType.DOCUMENT:
        document = cast("Document", source_row)
        return {"filename": document.filename, "kind": document.kind}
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


@dataclass(frozen=True, slots=True)
class Excluded:
    """One evidence item withheld from a supplier-facing message, and why."""

    evidence_id: UUID
    supplier_id: UUID | None
    reason: str


@dataclass(frozen=True, slots=True)
class MessageEvidence:
    """The evidence one supplier-facing message may cite, and what was withheld.

    The UI shows only ``len(excluded)`` and never a withheld supplier's name to
    the recipient (plan section 10): the reason strings here are for internal
    review, not the message itself.
    """

    allowed: list[EvidenceItem]
    excluded: list[Excluded]


async def _source_supplier_id(  # noqa: PLR0911 -- one return per source type
    session: AsyncSession, source_type: EvidenceSourceType, source_id: UUID
) -> UUID | None:
    """The supplier that owns an evidence item's source row, if any."""

    if source_type is EvidenceSourceType.PRICE_OBSERVATION:
        observation = await session.get(PriceObservation, source_id)
        return observation.supplier_id if observation is not None else None
    if source_type is EvidenceSourceType.QUOTE_LINE:
        line = await session.get(QuoteLine, source_id)
        quote = await session.get(SupplierQuote, line.supplier_quote_id) if line else None
        return quote.supplier_id if quote is not None else None
    if source_type is EvidenceSourceType.INVOICE_LINE:
        invoice_line = await session.get(InvoiceLine, source_id)
        invoice = await session.get(Invoice, invoice_line.invoice_id) if invoice_line else None
        return invoice.supplier_id if invoice is not None else None
    if source_type is EvidenceSourceType.CONTRACT_CONSTRAINT:
        constraint = await session.get(ContractConstraint, source_id)
        contract = await session.get(Contract, constraint.contract_id) if constraint else None
        return contract.supplier_id if contract is not None else None
    if source_type is EvidenceSourceType.NEGOTIATION_MESSAGE:
        message = await session.get(NegotiationMessage, source_id)
        return message.supplier_id if message is not None else None
    if source_type is EvidenceSourceType.DOCUMENT:
        source_document = await session.get(Document, source_id)
        return source_document.supplier_id if source_document is not None else None
    chunk = await session.get(DocumentChunk, source_id)
    document = await session.get(Document, chunk.document_id) if chunk else None
    return document.supplier_id if document is not None else None


async def _confidential_contract_ids(session: AsyncSession) -> set[UUID]:
    rows = await session.execute(
        select(ContractConstraint.contract_id).where(
            ContractConstraint.kind == ConstraintKind.CONFIDENTIALITY.value
        )
    )
    return set(rows.scalars().all())


async def _exclusion(
    session: AsyncSession,
    item: EvidenceItem,
    *,
    recipient_supplier_id: UUID,
    confidential_contract_ids: set[UUID],
) -> tuple[UUID | None, str | None]:
    """Whether ``item`` must stay out of a message to ``recipient_supplier_id``, and why."""

    if item.source_type is EvidenceSourceType.CONTRACT_CONSTRAINT:
        constraint = await session.get(ContractConstraint, item.source_id)
        if constraint is not None and constraint.contract_id in confidential_contract_ids:
            contract = await session.get(Contract, constraint.contract_id)
            supplier_id = contract.supplier_id if contract is not None else None
            if supplier_id != recipient_supplier_id:
                return supplier_id, _REASON_CONTRACT_CONFIDENTIALITY

    supplier_id = await _source_supplier_id(session, item.source_type, item.source_id)
    if supplier_id is None or supplier_id == recipient_supplier_id:
        return None, None

    supplier = await session.get(Supplier, supplier_id)
    if supplier is not None and supplier.do_not_cite:
        return supplier_id, _REASON_SUPPLIER_DO_NOT_CITE
    return None, None


async def build_for_message(session: AsyncSession, negotiation: Negotiation) -> MessageEvidence:
    """Assemble the evidence one negotiation's next supplier-facing message may cite.

    Reads the opportunity's evidence chain (built by #235/#440) and splits it
    into what may be sent to ``negotiation.supplier_id`` and what must not,
    per plan section 10: exclusion happens here, in code, never by asking a
    model to withhold anything. Buyer-facing screens read ``build_chain``
    directly and are unaffected -- this function is only for supplier-facing
    drafts (#253).
    """

    if negotiation.opportunity_id is None:
        return MessageEvidence(allowed=[], excluded=[])

    chain = await build_chain(session, EvidenceSubjectType.OPPORTUNITY, negotiation.opportunity_id)
    confidential_contract_ids = await _confidential_contract_ids(session)

    allowed: list[EvidenceItem] = []
    excluded: list[Excluded] = []
    calc_items: list[EvidenceItem] = []
    any_excluded = False

    for item in chain:
        if item.role is EvidenceRole.CALC:
            calc_items.append(item)
            continue
        supplier_id, reason = await _exclusion(
            session,
            item,
            recipient_supplier_id=negotiation.supplier_id,
            confidential_contract_ids=confidential_contract_ids,
        )
        if reason is None:
            allowed.append(item)
        else:
            excluded.append(
                Excluded(evidence_id=item.evidence_id, supplier_id=supplier_id, reason=reason)
            )
            any_excluded = True

    for item in calc_items:
        if any_excluded:
            excluded.append(
                Excluded(
                    evidence_id=item.evidence_id,
                    supplier_id=None,
                    reason=_REASON_DERIVED_FROM_CONFIDENTIAL,
                )
            )
        else:
            allowed.append(item)

    return MessageEvidence(allowed=allowed, excluded=excluded)
