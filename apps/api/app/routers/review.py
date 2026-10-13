"""Human review queue endpoints."""

import typing
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Integer, Select, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql.elements import ColumnElement

from app.auth.deps import require
from app.auth.permissions import Permission
from app.auth.principal import Principal, current_principal
from app.db.guard import current_tenant_id
from app.db.tenant import tenant_session
from app.errors import NotFound
from app.models.contract import Contract
from app.models.document import Document, DocumentKind
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.quote import QuoteLine
from app.models.review import ReviewAudience, ReviewItem, ReviewKind, ReviewStatus
from app.models.supplier import Supplier
from app.models.tenant import Role
from app.rules.names import REPLY_PREFIX
from app.schemas.review import DiscardAction, DismissRequest, ResolveAction, ReviewItemOut
from app.services import review as review_service
from app.services.review_names import review_names, review_supplier_id
from app.services.subject_link import subject_link

router = APIRouter(prefix="/review", tags=["review"])


def _age_days() -> ColumnElement[int]:
    return cast(
        func.floor(func.extract("epoch", func.now() - ReviewItem.created_at) / 86400),
        Integer,
    ).label("age_days")


def _subject_summary() -> ColumnElement[str | None]:
    # An email reads as its subject, like DocumentRead.display_name (#605).
    email_subject = func.nullif(
        func.btrim(
            func.regexp_replace(
                func.regexp_replace(Document.meta["subject"].astext, r"\s+", " ", "g"),
                REPLY_PREFIX,
                "",
                "i",
            )
        ),
        "",
    )
    document_filename = (
        select(
            case(
                (
                    Document.kind == DocumentKind.EMAIL.value,
                    func.coalesce(func.left(email_subject, 120), Document.filename),
                ),
                else_=Document.filename,
            )
        )
        .where(
            Document.id == ReviewItem.subject_id,
            Document.tenant_id == ReviewItem.tenant_id,
        )
        .limit(1)
        .scalar_subquery()
    )
    quote_line_description = (
        select(QuoteLine.supplier_description)
        .where(
            QuoteLine.id == ReviewItem.subject_id,
            QuoteLine.tenant_id == ReviewItem.tenant_id,
        )
        .limit(1)
        .scalar_subquery()
    )
    item_name = (
        select(CanonicalItem.name)
        .where(
            CanonicalItem.id == ReviewItem.subject_id,
            CanonicalItem.tenant_id == ReviewItem.tenant_id,
        )
        .limit(1)
        .scalar_subquery()
    )
    pack_item_name = (
        select(CanonicalItem.name)
        .join(ItemPack, ItemPack.canonical_item_id == CanonicalItem.id)
        .where(
            ItemPack.id == ReviewItem.subject_id,
            ItemPack.tenant_id == ReviewItem.tenant_id,
            CanonicalItem.tenant_id == ReviewItem.tenant_id,
        )
        .limit(1)
        .scalar_subquery()
    )
    catalog_label = (
        select(func.concat_ws(" · ", CatalogItem.description, Supplier.name))
        .join(Supplier, Supplier.id == CatalogItem.supplier_id)
        .where(
            CatalogItem.id == ReviewItem.subject_id,
            CatalogItem.tenant_id == ReviewItem.tenant_id,
            Supplier.tenant_id == ReviewItem.tenant_id,
        )
        .limit(1)
        .scalar_subquery()
    )
    contract_label = (
        select(func.concat_ws(" · ", Contract.reference, Supplier.name))
        .join(Supplier, Supplier.id == Contract.supplier_id)
        .where(
            Contract.id == ReviewItem.subject_id,
            Contract.tenant_id == ReviewItem.tenant_id,
            Supplier.tenant_id == ReviewItem.tenant_id,
        )
        .limit(1)
        .scalar_subquery()
    )
    return case(
        (ReviewItem.subject_type == "contract", contract_label),
        (ReviewItem.subject_type == "document", document_filename),
        (ReviewItem.subject_type == "quote_line", quote_line_description),
        (ReviewItem.subject_type.in_(("item", "canonical_item")), item_name),
        (ReviewItem.subject_type == "item_pack", pack_item_name),
        (ReviewItem.subject_type == "catalog_item", catalog_label),
        else_=None,
    ).label("subject_summary")


# The supplier a question is about, joined under its own name: the summary's
# subqueries join ``Supplier`` too and must not correlate to this one.
_QuestionSupplier = aliased(Supplier)


# An item, its age in days, its subject summary and the name of the supplier it is about.
Row = tuple[ReviewItem, int, str | None, str | None]


def _rows() -> Select[Row]:
    statement = select(
        ReviewItem, _age_days(), _subject_summary(), _QuestionSupplier.name
    ).outerjoin(
        _QuestionSupplier,
        (_QuestionSupplier.id == review_supplier_id())
        & (_QuestionSupplier.tenant_id == ReviewItem.tenant_id),
    )
    # The outer join makes the name nullable, which the typed select cannot know.
    return typing.cast("Select[Row]", statement)


async def _response(session: AsyncSession, row: Row) -> ReviewItemOut:
    item, age_days, subject_summary, supplier_name = row
    return ReviewItemOut(
        id=item.id,
        tenant_id=item.tenant_id,
        kind=ReviewKind(item.kind),
        subject_type=item.subject_type,
        subject_id=item.subject_id,
        reason=item.reason,
        status=ReviewStatus(item.status),
        resolution=item.resolution,
        payload=item.payload,
        resolved_by=item.resolved_by,
        resolved_at=item.resolved_at,
        dedupe_key=item.dedupe_key,
        audience=ReviewAudience(item.audience),
        created_at=item.created_at,
        updated_at=item.updated_at,
        age_days=int(age_days),
        subject_summary=subject_summary,
        subject_link=await subject_link(session, item.subject_type, item.subject_id),
        names=await review_names(session, item, supplier_name),
    )


def _visible_to(principal: Principal) -> list[ColumnElement[bool]]:
    """Admin-audience items (a missed contract notice) are not shown to buyers."""

    if principal.role == Role.ADMIN:
        return []
    return [ReviewItem.audience == ReviewAudience.BUYER.value]


async def _item_or_404(session: AsyncSession, item_id: UUID, principal: Principal) -> Row:
    row = (
        await session.execute(
            _rows().where(
                ReviewItem.id == item_id,
                ReviewItem.tenant_id == current_tenant_id.get(),
                *_visible_to(principal),
            )
        )
    ).one_or_none()
    if row is None:
        raise NotFound(f"Review item {item_id} was not found")
    return row._tuple()


@router.get("", response_model=list[ReviewItemOut])
async def list_review(  # noqa: PLR0913, PLR0917 -- list filters are the API contract
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    status: ReviewStatus | None = None,
    kind: ReviewKind | None = None,
    subject_type: Annotated[str | None, Query(pattern=r"^[^\x00]*$")] = None,
    supplier_id: UUID | None = None,
) -> list[ReviewItemOut]:
    """List review items, optionally filtered by lifecycle, subject and supplier.

    ``supplier_id`` keeps the questions about that supplier, the ones each names (#800).
    """

    filters = _visible_to(principal)
    if supplier_id is not None:
        filters.append(_QuestionSupplier.id == supplier_id)
    if status is not None:
        filters.append(ReviewItem.status == status.value)
    if kind is not None:
        filters.append(ReviewItem.kind == kind.value)
    if subject_type is not None:
        filters.append(ReviewItem.subject_type == subject_type)
    rows = (
        await session.execute(
            _rows()
            .where(ReviewItem.tenant_id == current_tenant_id.get(), *filters)
            .order_by(ReviewItem.created_at.desc(), ReviewItem.id.desc())
        )
    ).all()
    return [await _response(session, row._tuple()) for row in rows]


@router.get("/{item_id}", response_model=ReviewItemOut)
async def get_review(
    item_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ReviewItemOut:
    """Return one review item or a tenant-scoped 404."""

    return await _response(session, await _item_or_404(session, item_id, principal))


@router.post("/{item_id}/resolve", response_model=ReviewItemOut)
async def resolve_review(
    item_id: UUID,
    payload: ResolveAction,
    principal: Annotated[Principal, Depends(require(Permission.REVIEW_RESOLVE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ReviewItemOut:
    """Apply one typed action to an open review item."""

    item, *_ = await _item_or_404(session, item_id, principal)
    await review_service.resolve(session, item, payload, principal)
    return await _response(session, await _item_or_404(session, item_id, principal))


@router.post("/{item_id}/dismiss", response_model=ReviewItemOut)
async def dismiss_review(
    item_id: UUID,
    payload: DismissRequest,
    principal: Annotated[Principal, Depends(require(Permission.REVIEW_RESOLVE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ReviewItemOut:
    """Dismiss an open review item through the typed discard action."""

    item, *_ = await _item_or_404(session, item_id, principal)
    await review_service.resolve(
        session, item, DiscardAction(action="discard", reason=payload.reason), principal
    )
    return await _response(session, await _item_or_404(session, item_id, principal))


@router.post("/{item_id}/reopen", response_model=ReviewItemOut)
async def reopen_review(
    item_id: UUID,
    principal: Annotated[Principal, Depends(require(Permission.REVIEW_RESOLVE))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ReviewItemOut:
    """Ask a dismissed item-match question again while its supplier line is unmatched."""

    item, *_ = await _item_or_404(session, item_id, principal)
    await review_service.reopen(session, item, principal)
    return await _response(session, await _item_or_404(session, item_id, principal))


__all__ = ["router"]
