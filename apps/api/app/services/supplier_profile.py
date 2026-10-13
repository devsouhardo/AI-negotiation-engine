"""Read-only supplier profile aggregates."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import (
    ColumnElement,
    Date,
    Numeric,
    and_,
    case,
    cast,
    func,
    or_,
    select,
    text,
    true,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.errors import NotFound
from app.models.audit import AuditLog
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.document import Document, DocumentKind
from app.models.enums import LineType
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CatalogItem
from app.models.review import ReviewAudience, ReviewItem, ReviewStatus
from app.models.supplier import Supplier, SupplierContact
from app.models.tenant import AppUser
from app.rules.contract_dates import ExpiryStatus, expiry_state
from app.schemas.supplier import ContactOut, SupplierList, SupplierListRow
from app.services.policy import base_currency, get_or_create_policy
from app.services.review_names import review_supplier_id
from app.services.supplier_score import supplier_score_history


class Contact(ContactOut):
    """Supplier contact included in a profile."""


class SupplierSummary(BaseModel):
    """Supplier identity and policy fields included in a profile."""

    id: UUID
    name: str
    score: Decimal | None
    score_components: dict[str, int | None] | None
    do_not_cite: bool


class ContractSummary(BaseModel):
    """Contract dates and the structured constraints useful to profile consumers."""

    id: UUID
    reference: str | None
    effective_at: date
    expires_at: date | None
    has_confidentiality: bool
    price_cap_pct: Decimal | None
    expiry_status: ExpiryStatus
    renewed_until: date | None
    renewal_notice_missed: bool


class DoNotCiteChange(BaseModel):
    """The latest change to a supplier's Do not cite, read from the audit log.

    ``contract``: a confidential contract turned it on; ``person``: someone set it
    (``actor_name``); ``system``: APRON created the supplier with it on.
    """

    source: Literal["contract", "person", "system"]
    at: datetime
    actor_name: str | None


class SupplierProfile(BaseModel):
    """The deterministic, tenant-scoped supplier profile response."""

    supplier: SupplierSummary
    spend_12m: dict[str, Decimal]
    invoice_count_12m: int
    item_count: int
    last_document_at: datetime | None
    last_document_kind: DocumentKind | None
    contacts: list[Contact]
    contracts: list[ContractSummary]
    open_review_items: int
    do_not_cite_change: DoNotCiteChange | None


def _invoice_window(as_of: date) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    """Invoices issued in the 12 months up to ``as_of``: the spend window."""

    as_of_sql = cast(as_of, Date)
    window_start = as_of_sql - text("INTERVAL '12 months'")
    return Invoice.issued_at >= window_start, Invoice.issued_at <= as_of_sql


# Spend is goods and freight lines; tax and fees are not what a supplier is paid for.
_SPEND_LINES = InvoiceLine.line_type.in_((LineType.GOODS.value, LineType.FREIGHT.value))


def _dates_need_review() -> ColumnElement[bool]:
    """A contract whose dates wait for a person; it is left out of summaries until then."""

    return (
        select(ContractConstraint.id)
        .where(
            ContractConstraint.contract_id == Contract.id,
            ContractConstraint.kind == ConstraintKind.DATES.value,
            ContractConstraint.needs_review.is_(True),
        )
        .correlate(Contract)
        .exists()
    )


async def _do_not_cite_change(session: AsyncSession, supplier_id: UUID) -> DoNotCiteChange | None:
    """The newest audit row that set this supplier's Do not cite: who did it and when."""

    row = (
        await session.execute(
            select(AuditLog.action, AuditLog.actor_type, AuditLog.created_at, AppUser.name)
            .outerjoin(AppUser, AppUser.id == AuditLog.actor_id)
            .where(
                AuditLog.entity_type == "supplier",
                AuditLog.entity_id == supplier_id,
                or_(
                    AuditLog.action.in_(("supplier.create", "supplier.do_not_cite")),
                    and_(
                        AuditLog.action == "supplier.update",
                        AuditLog.before["do_not_cite"]
                        .as_string()
                        .is_distinct_from(AuditLog.after["do_not_cite"].as_string()),
                    ),
                ),
            )
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    if row.action == "supplier.do_not_cite":
        return DoNotCiteChange(source="contract", at=row.created_at, actor_name=None)
    if row.actor_type == "user":
        return DoNotCiteChange(source="person", at=row.created_at, actor_name=row.name)
    return DoNotCiteChange(source="system", at=row.created_at, actor_name=None)


async def profile(session: AsyncSession, supplier_id: UUID, as_of: date) -> SupplierProfile:
    """Build one supplier profile using tenant-scoped aggregate queries."""

    supplier = await session.scalar(
        select(Supplier).where(
            Supplier.id == supplier_id,
            Supplier.tenant_id == current_tenant_id.get(),
        )
    )
    if supplier is None:
        raise NotFound(f"Supplier {supplier_id} was not found")

    invoice_window = (Invoice.supplier_id == supplier_id, *_invoice_window(as_of))

    spend_rows = (
        await session.execute(
            select(
                Invoice.currency,
                func.sum(InvoiceLine.quantity * InvoiceLine.unit_price).label("amount"),
            )
            .join(InvoiceLine, InvoiceLine.invoice_id == Invoice.id)
            .where(*invoice_window, _SPEND_LINES)
            .group_by(Invoice.currency)
        )
    ).all()
    spend_12m: dict[str, Decimal] = {
        currency: amount for currency, amount in spend_rows if amount is not None
    }

    invoice_count = int(
        await session.scalar(select(func.count(Invoice.id)).where(*invoice_window)) or 0
    )

    item_count = int(
        await session.scalar(
            select(func.count(func.distinct(CatalogItem.canonical_item_id))).where(
                CatalogItem.supplier_id == supplier_id,
                CatalogItem.canonical_item_id.is_not(None),
            )
        )
        or 0
    )

    contacts = list(
        (
            await session.scalars(
                select(SupplierContact)
                .where(SupplierContact.supplier_id == supplier_id)
                .order_by(SupplierContact.email, SupplierContact.id)
            )
        ).all()
    )

    confidentiality = case(
        (
            and_(
                ContractConstraint.kind == ConstraintKind.CONFIDENTIALITY.value,
                ContractConstraint.value["pricing_confidential"].as_boolean().is_(true()),
            ),
            1,
        ),
        else_=0,
    )
    price_cap = case(
        (
            ContractConstraint.kind == ConstraintKind.PRICE_ADJUSTMENT.value,
            cast(ContractConstraint.value["cap_pct"].as_string(), Numeric(18, 6)),
        ),
        else_=None,
    )
    contract_rows = (
        await session.execute(
            select(
                Contract.id,
                Contract.reference,
                Contract.effective_at,
                Contract.expires_at,
                func.max(confidentiality).label("has_confidentiality"),
                func.max(price_cap).label("price_cap_pct"),
            )
            .outerjoin(
                ContractConstraint,
                and_(
                    ContractConstraint.contract_id == Contract.id,
                    ContractConstraint.needs_review.is_(False),
                ),
            )
            .where(Contract.supplier_id == supplier_id, ~_dates_need_review())
            .group_by(Contract.id, Contract.reference, Contract.effective_at, Contract.expires_at)
            .order_by(Contract.effective_at.desc(), Contract.id.desc())
        )
    ).all()

    renewal_rows = (
        await session.scalars(
            select(ContractConstraint).where(
                ContractConstraint.contract_id.in_([row.id for row in contract_rows]),
                ContractConstraint.kind == ConstraintKind.RENEWAL.value,
            )
        )
    ).all()
    renewals: dict[UUID, list[ContractConstraint]] = {}
    for constraint in renewal_rows:
        renewals.setdefault(constraint.contract_id, []).append(constraint)
    today = datetime.now(UTC).date()
    expiry_states = {
        row.id: expiry_state(row.expires_at, renewals.get(row.id, []), today)
        for row in contract_rows
    }

    last_document = (
        await session.execute(
            select(Document.created_at, Document.kind)
            .where(Document.supplier_id == supplier_id)
            .order_by(Document.created_at.desc(), Document.id.desc())
            .limit(1)
        )
    ).first()

    # The questions Check lists for this supplier (#800). ponytail: buyer-audience only,
    # so a buyer never sees a count with nothing behind it; an admin's missed contract
    # notices are left out until the profile knows who asks.
    open_review_items = int(
        await session.scalar(
            select(func.count(ReviewItem.id)).where(
                review_supplier_id() == supplier_id,
                ReviewItem.status == ReviewStatus.OPEN.value,
                ReviewItem.audience == ReviewAudience.BUYER.value,
            )
        )
        or 0
    )

    score_components = await session.scalar(
        select(supplier_score_history.c.components)
        .where(
            supplier_score_history.c.tenant_id == current_tenant_id.get(),
            supplier_score_history.c.supplier_id == supplier_id,
        )
        .order_by(supplier_score_history.c.scored_at.desc(), supplier_score_history.c.id.desc())
        .limit(1)
    )

    return SupplierProfile(
        supplier=SupplierSummary(
            id=supplier.id,
            name=supplier.name,
            score=supplier.score,
            score_components=score_components,
            do_not_cite=supplier.do_not_cite,
        ),
        spend_12m=spend_12m,
        invoice_count_12m=invoice_count,
        item_count=item_count,
        last_document_at=None if last_document is None else last_document.created_at,
        last_document_kind=(None if last_document is None else DocumentKind(last_document.kind)),
        contacts=[Contact.model_validate(contact) for contact in contacts],
        contracts=[
            ContractSummary(
                id=contract.id,
                reference=contract.reference,
                effective_at=contract.effective_at,
                expires_at=contract.expires_at,
                has_confidentiality=bool(contract.has_confidentiality),
                price_cap_pct=contract.price_cap_pct,
                expiry_status=expiry_states[contract.id].status,
                renewed_until=expiry_states[contract.id].renewed_until,
                renewal_notice_missed=expiry_states[contract.id].notice_missed,
            )
            for contract in contract_rows
        ],
        open_review_items=open_review_items,
        do_not_cite_change=await _do_not_cite_change(session, supplier_id),
    )


async def overview(session: AsyncSession, as_of: date) -> SupplierList:
    """Every supplier for the Suppliers list, biggest 12-month spend first.

    Spend in the tenant's base currency orders the list; a supplier paid only in other
    currencies follows, then those with no spend, each group by name. Currencies are
    never converted or added together.
    """

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("the supplier overview needs tenant context")
    currency = await base_currency(session, tenant_id)
    minimum = (await get_or_create_policy(session, tenant_id)).min_supplier_score

    # ponytail: one response with every supplier; page it when a tenant passes a few hundred.
    suppliers = (await session.scalars(select(Supplier).order_by(Supplier.name, Supplier.id))).all()

    spend: dict[UUID, dict[str, Decimal]] = {}
    for supplier_id, invoice_currency, amount in await session.execute(
        select(
            Invoice.supplier_id,
            Invoice.currency,
            func.sum(InvoiceLine.quantity * InvoiceLine.unit_price),
        )
        .join(InvoiceLine, InvoiceLine.invoice_id == Invoice.id)
        .where(*_invoice_window(as_of), _SPEND_LINES)
        .group_by(Invoice.supplier_id, Invoice.currency)
    ):
        if amount is not None:
            spend.setdefault(supplier_id, {})[invoice_currency] = amount

    item_counts: dict[UUID, int] = {
        supplier_id: int(count)
        for supplier_id, count in await session.execute(
            select(
                CatalogItem.supplier_id, func.count(func.distinct(CatalogItem.canonical_item_id))
            )
            .where(CatalogItem.canonical_item_id.is_not(None))
            .group_by(CatalogItem.supplier_id)
        )
    }

    # Newest first, so a supplier's first reference is its current contract's.
    references: dict[UUID, list[str | None]] = {}
    for supplier_id, reference in await session.execute(
        select(Contract.supplier_id, Contract.reference)
        .where(~_dates_need_review())
        .order_by(Contract.effective_at.desc(), Contract.id.desc())
    ):
        references.setdefault(supplier_id, []).append(reference)

    def order(supplier: Supplier) -> tuple[int, Decimal, str]:
        amounts = spend.get(supplier.id, {})
        if currency in amounts:
            return (0, -amounts[currency], supplier.name)
        return (1 if amounts else 2, Decimal(0), supplier.name)

    return SupplierList(
        base_currency=currency,
        score_minimum=minimum,
        items=[
            SupplierListRow(
                id=supplier.id,
                name=supplier.name,
                score=supplier.score,
                do_not_cite=supplier.do_not_cite,
                below_minimum=supplier.score is not None and supplier.score < minimum,
                spend_12m=spend.get(supplier.id, {}),
                item_count=item_counts.get(supplier.id, 0),
                contract_count=len(references.get(supplier.id, [])),
                contract_reference=next(iter(references.get(supplier.id, [])), None),
            )
            for supplier in sorted(suppliers, key=order)
        ],
    )


__all__ = [
    "Contact",
    "ContractSummary",
    "DoNotCiteChange",
    "SupplierProfile",
    "SupplierSummary",
    "overview",
    "profile",
]
