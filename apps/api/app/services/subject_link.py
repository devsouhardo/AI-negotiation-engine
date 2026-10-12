"""Resolve a review, approval or run subject to the web screen that shows it (#589).

The subject id is often a child row (a negotiation message, an item pack, a
contract constraint, a quote line); the screen loads by its parent. The API
knows the parent, so it resolves the link once and every screen renders it.
"""

from collections.abc import Awaitable, Callable
from urllib.parse import urlencode
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contract import Contract, ContractConstraint
from app.models.document import Document
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.quote import QuoteLine, SupplierQuote
from app.schemas.subject_link import SubjectLink, SubjectRoute

_TABULAR_MIMES = frozenset(
    {
        "text/csv",
        "application/csv",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
)


def _link(
    route: SubjectRoute, params: dict[str, str] | None = None, search: dict[str, str] | None = None
) -> SubjectLink:
    params = params or {}
    search = search or {}
    path: str = route
    for key, value in params.items():
        path = path.replace(f"${key}", value)
    href = f"{path}?{urlencode(search)}" if search else path
    return SubjectLink(route=route, params=params, search=search, href=href)


def _is_tabular(document: Document) -> bool:
    filename = (document.filename or "").lower()
    return (document.mime or "") in _TABULAR_MIMES or filename.endswith((".csv", ".xlsx", ".xls"))


async def _document_link(session: AsyncSession, document_id: UUID) -> SubjectLink | None:
    document = await session.get(Document, document_id)
    if document is not None and _is_tabular(document):
        return _link("/documents/$id/map", {"id": str(document_id)})
    return _link("/documents", search={"highlight": str(document_id)})


async def _negotiation(session: AsyncSession, subject_id: UUID) -> SubjectLink | None:
    if await session.get(Negotiation, subject_id) is None:
        return None
    return _link("/negotiations/$id", {"id": str(subject_id)})


async def _negotiation_message(session: AsyncSession, subject_id: UUID) -> SubjectLink | None:
    message = await session.get(NegotiationMessage, subject_id)
    if message is None or message.negotiation_id is None:
        return None
    return _link("/negotiations/$id", {"id": str(message.negotiation_id)})


async def _item(session: AsyncSession, subject_id: UUID) -> SubjectLink | None:
    if await session.get(CanonicalItem, subject_id) is None:
        return None
    return _link("/items/$id", {"id": str(subject_id)})


async def _item_pack(session: AsyncSession, subject_id: UUID) -> SubjectLink | None:
    pack = await session.get(ItemPack, subject_id)
    return None if pack is None else _link("/items/$id", {"id": str(pack.canonical_item_id)})


async def _catalog_item(session: AsyncSession, subject_id: UUID) -> SubjectLink | None:
    catalog_item = await session.get(CatalogItem, subject_id)
    if catalog_item is None:
        return None
    # A mapped one opens its canonical item (#759); an unmapped one is matched
    # in Check, one question at a time (#792).
    if catalog_item.canonical_item_id is not None:
        return _link("/items/$id", {"id": str(catalog_item.canonical_item_id)})
    return _link("/review", search={"review_kind": "item_match"})


async def _contract(session: AsyncSession, subject_id: UUID) -> SubjectLink | None:
    if await session.get(Contract, subject_id) is None:
        return None
    return _link("/contracts/$id", {"id": str(subject_id)})


async def _contract_constraint(session: AsyncSession, subject_id: UUID) -> SubjectLink | None:
    constraint = await session.get(ContractConstraint, subject_id)
    return (
        None if constraint is None else _link("/contracts/$id", {"id": str(constraint.contract_id)})
    )


async def _quote_line(session: AsyncSession, subject_id: UUID) -> SubjectLink | None:
    line = await session.get(QuoteLine, subject_id)
    if line is None:
        return None
    if line.canonical_item_id is not None:
        return _link("/compare", search={"itemId": str(line.canonical_item_id)})
    quote = await session.get(SupplierQuote, line.supplier_quote_id)
    if quote is not None and quote.rfq_id is not None:
        return _link("/compare", search={"rfqId": str(quote.rfq_id)})
    if quote is not None and quote.document_id is not None:
        return await _document_link(session, quote.document_id)
    return None


async def _opportunity(_session: AsyncSession, subject_id: UUID) -> SubjectLink | None:
    return _link("/opportunities", search={"id": str(subject_id)})


async def _savings_event(_session: AsyncSession, _subject_id: UUID) -> SubjectLink | None:
    return _link("/savings")


_RESOLVERS: dict[str, Callable[[AsyncSession, UUID], Awaitable[SubjectLink | None]]] = {
    "document": _document_link,
    "negotiation": _negotiation,
    "negotiation_message": _negotiation_message,
    "item": _item,
    "canonical_item": _item,
    "item_pack": _item_pack,
    "catalog_item": _catalog_item,
    "contract": _contract,
    "contract_constraint": _contract_constraint,
    "quote_line": _quote_line,
    "opportunity": _opportunity,
    "savings_event": _savings_event,
}


async def subject_link(
    session: AsyncSession, subject_type: str | None, subject_id: UUID | None
) -> SubjectLink | None:
    """The screen for a subject, or ``None`` when no screen shows it."""

    if subject_type is None or subject_id is None:
        return None
    resolver = _RESOLVERS.get(subject_type)
    return None if resolver is None else await resolver(session, subject_id)


__all__ = ["subject_link"]
