"""Read-only supplier profile aggregates."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Date, Numeric, and_, case, cast, func, select, text, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.errors import NotFound
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.document import Document, DocumentKind
from app.models.enums import LineType
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CatalogItem
from app.models.review import ReviewItem, ReviewStatus
from app.models.supplier import Supplier, SupplierContact
from app.rules.contract_dates import ExpiryStatus, expiry_state
from app.schemas.supplier import ContactOut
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

    as_of_sql = cast(as_of, Date)
    window_start = as_of_sql - text("INTERVAL '12 months'")
    invoice_window = (
        Invoice.supplier_id == supplier_id,
        Invoice.issued_at >= window_start,
        Invoice.issued_at <= as_of_sql,
    )

    spend_rows = (
        await session.execute(
            select(
                Invoice.currency,
                func.sum(InvoiceLine.quantity * InvoiceLine.unit_price).label("amount"),
            )
            .join(InvoiceLine, InvoiceLine.invoice_id == Invoice.id)
            .where(
                *invoice_window,
                InvoiceLine.line_type.in_((LineType.GOODS.value, LineType.FREIGHT.value)),
            )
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
    dates_need_review = (
        select(ContractConstraint.id)
        .where(
            ContractConstraint.contract_id == Contract.id,
            ContractConstraint.kind == ConstraintKind.DATES.value,
            ContractConstraint.needs_review.is_(True),
        )
        .correlate(Contract)
        .exists()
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
            .where(Contract.supplier_id == supplier_id, ~dates_need_review)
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

    open_review_items = int(
        await session.scalar(
            select(func.count(ReviewItem.id)).where(
                ReviewItem.subject_type == "supplier",
                ReviewItem.subject_id == supplier_id,
                ReviewItem.status == ReviewStatus.OPEN.value,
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
    )


__all__ = ["Contact", "ContractSummary", "SupplierProfile", "SupplierSummary", "profile"]
