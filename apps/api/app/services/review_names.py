"""Which supplier a review question is about, and the names it is worded with (#783, #800).

Check words each question from these; it never computes a number. Rows are read
with ``session.get`` so subjects ``subject_link`` already loaded come from the
identity map.
"""

from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy import Uuid, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import ScalarSelect

from app.models.contract import Contract, ContractConstraint
from app.models.document import Document
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.opportunity import Opportunity
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewItem, ReviewKind
from app.models.savings import SavingsEvent
from app.schemas.review import ReviewNames

_Owned = (
    type[CatalogItem] | type[Contract] | type[SavingsEvent] | type[Opportunity] | type[Negotiation]
)


def _owner(model: _Owned) -> ScalarSelect[UUID]:
    """The ``supplier_id`` of the review item's subject row in ``model``."""

    return (
        select(model.supplier_id)
        .where(model.id == ReviewItem.subject_id, model.tenant_id == ReviewItem.tenant_id)
        .scalar_subquery()
    )


def review_supplier_id() -> ColumnElement[UUID | None]:
    """The supplier a review question is about, correlated to ``ReviewItem``.

    One definition for the supplier a question names, Check's supplier filter and
    a supplier record's open questions. A quarantined email counts for the supplier
    it claims; a pack question for the supplier whose newest quote line, else
    supplier item, is priced in that pack. Canonical-item questions have none.
    """

    subject, tenant = ReviewItem.subject_id, ReviewItem.tenant_id
    claimed = cast(ReviewItem.payload["claimed_supplier_id"].astext, Uuid)
    document = select(func.coalesce(Document.supplier_id, claimed)).where(
        Document.id == subject, Document.tenant_id == tenant
    )
    quote_line = (
        select(SupplierQuote.supplier_id)
        .join(QuoteLine, QuoteLine.supplier_quote_id == SupplierQuote.id)
        .where(QuoteLine.id == subject, QuoteLine.tenant_id == tenant)
    )
    pack_quote = (
        select(SupplierQuote.supplier_id)
        .join(QuoteLine, QuoteLine.supplier_quote_id == SupplierQuote.id)
        .where(QuoteLine.item_pack_id == subject, QuoteLine.tenant_id == tenant)
        .order_by(QuoteLine.created_at.desc(), QuoteLine.id.desc())
    )
    pack_catalog = (
        select(CatalogItem.supplier_id)
        .where(CatalogItem.item_pack_id == subject, CatalogItem.tenant_id == tenant)
        .order_by(CatalogItem.created_at.desc(), CatalogItem.id.desc())
    )
    message = (
        select(func.coalesce(NegotiationMessage.supplier_id, Negotiation.supplier_id))
        .outerjoin(Negotiation, Negotiation.id == NegotiationMessage.negotiation_id)
        .where(NegotiationMessage.id == subject, NegotiationMessage.tenant_id == tenant)
    )
    constraint = (
        select(Contract.supplier_id)
        .join(ContractConstraint, ContractConstraint.contract_id == Contract.id)
        .where(ContractConstraint.id == subject, ContractConstraint.tenant_id == tenant)
    )

    return case(
        (ReviewItem.subject_type == "supplier", subject),
        (ReviewItem.subject_type == "document", document.limit(1).scalar_subquery()),
        (ReviewItem.subject_type == "catalog_item", _owner(CatalogItem)),
        (ReviewItem.subject_type == "contract", _owner(Contract)),
        (ReviewItem.subject_type == "savings_event", _owner(SavingsEvent)),
        (ReviewItem.subject_type == "opportunity", _owner(Opportunity)),
        (ReviewItem.subject_type == "negotiation", _owner(Negotiation)),
        (ReviewItem.subject_type == "quote_line", quote_line.limit(1).scalar_subquery()),
        (ReviewItem.subject_type == "negotiation_message", message.limit(1).scalar_subquery()),
        (ReviewItem.subject_type == "contract_constraint", constraint.limit(1).scalar_subquery()),
        (
            ReviewItem.subject_type == "item_pack",
            func.coalesce(
                pack_quote.limit(1).scalar_subquery(), pack_catalog.limit(1).scalar_subquery()
            ),
        ),
        else_=None,
    )


async def _item(session: AsyncSession, item_id: UUID | None) -> CanonicalItem | None:
    return None if item_id is None else await session.get(CanonicalItem, item_id)


async def _sender(session: AsyncSession, item: ReviewItem) -> ReviewNames:
    document = await session.get(Document, item.subject_id)
    if document is None:
        return ReviewNames()
    original_from = document.meta.get("original_from")
    address = (
        original_from.get("address")
        if isinstance(original_from, dict)
        else document.meta.get("header_from")
    )
    return ReviewNames(sender_address=str(address) if address else None)


async def _item_of(session: AsyncSession, row: SavingsEvent | Opportunity | None) -> ReviewNames:
    item = None if row is None else await _item(session, row.canonical_item_id)
    return ReviewNames() if item is None else ReviewNames(item_name=item.name)


async def _pack(session: AsyncSession, pack_id: UUID) -> ReviewNames:
    pack = await session.get(ItemPack, pack_id)
    if pack is None:
        return ReviewNames()
    item = await _item(session, pack.canonical_item_id)
    names = ReviewNames(
        item_name=None if item is None else item.name,
        base_unit=None if item is None else item.base_unit,
        pack_name=pack.pack_name,
        proposed_units=None if pack.confirmed else pack.units_per_pack,
    )
    # The newest quote line in this pack is the supplier text that names it, as
    # ``review_supplier_id`` picks its supplier.
    quoted = (
        await session.execute(
            select(QuoteLine, SupplierQuote)
            .join(SupplierQuote, SupplierQuote.id == QuoteLine.supplier_quote_id)
            .where(QuoteLine.item_pack_id == pack.id)
            .order_by(QuoteLine.created_at.desc(), QuoteLine.id.desc())
            .limit(1)
        )
    ).first()
    if quoted is not None:
        line, quote = quoted
        return names.model_copy(
            update={
                "quote_text": line.evidence_span or line.supplier_description,
                "quote_reference": quote.reference,
            }
        )
    # No quote: a supplier item priced in this pack (an invoice or PO line's).
    description = await session.scalar(
        select(CatalogItem.description)
        .where(CatalogItem.item_pack_id == pack.id)
        .order_by(CatalogItem.created_at.desc(), CatalogItem.id.desc())
        .limit(1)
    )
    return names.model_copy(update={"quote_text": description})


async def _catalog_item(session: AsyncSession, catalog_item_id: UUID) -> ReviewNames:
    catalog_item = await session.get(CatalogItem, catalog_item_id)
    if catalog_item is None:
        return ReviewNames()
    item = await _item(session, catalog_item.canonical_item_id)
    return ReviewNames(
        item_name=None if item is None else item.name,
        base_unit=None if item is None else item.base_unit,
        quote_text=catalog_item.description,
    )


async def _savings_event(session: AsyncSession, event_id: UUID) -> ReviewNames:
    return await _item_of(session, await session.get(SavingsEvent, event_id))


async def _opportunity(session: AsyncSession, opportunity_id: UUID) -> ReviewNames:
    return await _item_of(session, await session.get(Opportunity, opportunity_id))


async def _canonical_item(session: AsyncSession, item_id: UUID) -> ReviewNames:
    item = await _item(session, item_id)
    return (
        ReviewNames()
        if item is None
        else ReviewNames(item_name=item.name, base_unit=item.base_unit)
    )


_BY_SUBJECT: dict[str, Callable[[AsyncSession, UUID], Awaitable[ReviewNames]]] = {
    "savings_event": _savings_event,
    "opportunity": _opportunity,
    "item_pack": _pack,
    "catalog_item": _catalog_item,
    "canonical_item": _canonical_item,
    "item": _canonical_item,
}


async def review_names(
    session: AsyncSession, item: ReviewItem, supplier_name: str | None
) -> ReviewNames:
    """The names and stored values ``item``'s question needs.

    ``supplier_name`` is the name of ``review_supplier_id``'s supplier, read with the item.
    """

    if item.subject_type == "document" and item.kind == ReviewKind.SENDER_MISMATCH:
        names = await _sender(session, item)
    else:
        read = _BY_SUBJECT.get(item.subject_type)
        names = ReviewNames() if read is None else await read(session, item.subject_id)
    return names.model_copy(update={"supplier_name": supplier_name})


__all__ = ["review_names", "review_supplier_id"]
