"""SQL-only savings funnel analytics.

Savings amounts are persisted by the opportunity/realization writers after
normalization. Historical FX rows are joined through correlated SQL lookups at
the event's stage baseline date, so no live provider call or Python-side
aggregation can change a report.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal, cast
from uuid import UUID

from sqlalchemy import (
    Boolean,
    Date,
    String,
    and_,
    case,
    func,
    literal,
    not_,
    null,
    or_,
    select,
    text,
    union_all,
)
from sqlalchemy import cast as sql_cast
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import Select

from app.db.guard import current_tenant_id
from app.models.approval import Approval, ApprovalStatus
from app.models.document import Document
from app.models.evidence import Evidence, EvidenceLink, EvidenceRole, EvidenceSourceType
from app.models.fx import FxOverride, FxRate
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem
from app.models.negotiation import NegotiationMessage
from app.models.opportunity import Opportunity, OpportunityConfidence, OpportunityKind
from app.models.price_observation import PriceObservation, SourceType
from app.models.purchase import PurchaseOrder, PurchaseOrderLine
from app.models.quote import QuoteLine
from app.models.savings import SavingsEvent, SavingsStage
from app.models.supplier import Supplier
from app.models.tenant import AppUser
from app.models.tenant_settings import TenantSettings
from app.schemas.savings import (
    SavingsByResponse,
    SavingsByRow,
    SavingsEventRead,
    SavingsEvidenceRef,
    SavingsPeriod,
    SavingsStageCounts,
    SavingsSummary,
)

Dimension = Literal["supplier", "item", "month"]
SqlCondition = Any
SqlValue = Any

# Opportunity kinds whose alternative is the lower price a saving was found at. An
# anomaly's or a contract breach's alternative is the raised price, so they carry none.
_FOUND_AT_ALTERNATIVE = (OpportunityKind.CHEAPER_QUOTE.value, OpportunityKind.CONSOLIDATION.value)

_REACHED: dict[str, tuple[str, ...]] = {
    "identified": tuple(stage.value for stage in SavingsStage if stage != SavingsStage.CANCELLED),
    "asked": tuple(
        stage.value for stage in (SavingsStage.ASKED, SavingsStage.AGREED, SavingsStage.REALIZED)
    ),
    "agreed": tuple(stage.value for stage in (SavingsStage.AGREED, SavingsStage.REALIZED)),
    "realized": (SavingsStage.REALIZED.value,),
}
_ZERO = Decimal("0")
_ONE = Decimal("1")
_FX_LOOKBACK_DAYS = 7


def _tenant_id() -> UUID:
    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("savings analytics requires with_tenant()")
    return tenant_id


def _period_bounds(
    period_from: date | None, period_to: date | None
) -> tuple[datetime | None, datetime | None]:
    """Turn inclusive dates into UTC datetime bounds for timestamp columns."""

    lower = None if period_from is None else datetime.combine(period_from, time.min, tzinfo=UTC)
    # date.max has no next day; it bounds nothing.
    upper = (
        None
        if period_to is None or period_to == date.max
        else datetime.combine(period_to + timedelta(days=1), time.min, tzinfo=UTC)
    )
    return lower, upper


def _date_filter(
    timestamp_column: SqlValue,
    period_from: date | None,
    period_to: date | None,
) -> list[SqlCondition]:
    lower, upper = _period_bounds(period_from, period_to)
    filters: list[SqlCondition] = [timestamp_column.is_not(None)]
    if lower is not None:
        filters.append(timestamp_column >= lower)
    if upper is not None:
        filters.append(timestamp_column < upper)
    return filters


async def _base_currency(session: AsyncSession, tenant_id: UUID) -> str:
    currency = await session.scalar(
        select(TenantSettings.base_currency).where(TenantSettings.tenant_id == tenant_id)
    )
    return str(currency or "USD")


def _ecb_rate(
    *,
    currency: SqlValue,
    on_date: SqlValue,
) -> SqlValue:
    """Build a correlated SQL lookup for the persisted ECB rate snapshot."""

    return (
        select(FxRate.rate)
        .where(
            FxRate.quote == currency,
            FxRate.rate_date <= on_date,
            FxRate.rate_date >= on_date - text(f"INTERVAL '{_FX_LOOKBACK_DAYS} days'"),
        )
        .order_by(FxRate.rate_date.desc())
        .limit(1)
        .correlate(SavingsEvent)
        .scalar_subquery()
    )


def _override_rate(
    *,
    tenant_id: UUID,
    currency: SqlValue,
    on_date: SqlValue,
) -> SqlValue:
    """Build a correlated SQL lookup for a persisted tenant fallback rate."""

    return (
        select(FxOverride.rate_to_base)
        .where(
            FxOverride.tenant_id == tenant_id,
            FxOverride.currency == currency,
            FxOverride.valid_from <= on_date,
        )
        .order_by(FxOverride.valid_from.desc())
        .limit(1)
        .correlate(SavingsEvent)
        .scalar_subquery()
    )


def _converted_amount(
    *,
    amount_column: SqlValue,
    baseline_column: SqlValue,
    tenant_id: UUID,
    base_currency: str,
) -> SqlValue:
    """Convert one stored amount using only SQL-visible historical FX rows.

    ``FxRate`` follows the pure FX rule's EUR triangulation contract.  A tenant
    override is a direct ``currency -> base`` rate and takes precedence for
    conversion into the tenant base, matching ``fx_for_session``.
    ``baseline_column`` is identified_at for identified/asked and agreed_at
    (falling back to identified_at) for agreed/realized.
    """

    baseline_date = sql_cast(baseline_column, Date)
    source_currency = SavingsEvent.currency
    source_is_base = source_currency == base_currency
    source_is_eur = source_currency == "EUR"
    source_rate = case(
        (source_is_eur, literal(_ONE)),
        else_=_ecb_rate(currency=source_currency, on_date=baseline_date),
    )
    base_rate = (
        literal(_ONE)
        if base_currency == "EUR"
        else _ecb_rate(currency=literal(base_currency), on_date=baseline_date)
    )
    direct_override = _override_rate(
        tenant_id=tenant_id,
        currency=source_currency,
        on_date=baseline_date,
    )
    ecb_converted = amount_column / source_rate * base_rate
    override_converted = amount_column * direct_override
    return case(
        (source_is_base, amount_column),
        (direct_override.is_not(None), override_converted),
        else_=ecb_converted,
    )


def _unavailable_reason(base_currency: str) -> str:
    return f"no FX rate converts every amount into {base_currency}"


def _unconvertible(amount_column: SqlValue, converted: SqlValue) -> SqlCondition:
    """A stored amount whose conversion found no rate: refuse, never count it as 0 (#646)."""

    return and_(amount_column.is_not(None), converted.is_(None))


def _stage_filter(
    timestamp_column: SqlValue,
    status_values: Sequence[str],
    period_from: date | None,
    period_to: date | None,
) -> list[SqlCondition]:
    return [
        SavingsEvent.status.in_(status_values),
        *_date_filter(timestamp_column, period_from, period_to),
    ]


def _any_stage_in(period_from: date | None, period_to: date | None) -> SqlCondition:
    """An event belongs to a period when any stage it reached falls inside it (#611)."""

    return or_(
        *(
            and_(*_date_filter(column, period_from, period_to))
            for column in (
                SavingsEvent.identified_at,
                SavingsEvent.asked_at,
                SavingsEvent.agreed_at,
                SavingsEvent.realized_at,
            )
        )
    )


async def summary(
    session: AsyncSession,
    *,
    period_from: date | None = None,
    period_to: date | None = None,
) -> SavingsSummary:
    """Return four independent funnel sums from one SQL aggregate query."""

    tenant_id = _tenant_id()
    base_currency = await _base_currency(session, tenant_id)
    identified_filters = _stage_filter(
        SavingsEvent.identified_at,
        _REACHED["identified"],
        period_from,
        period_to,
    )
    asked_filters = _stage_filter(
        SavingsEvent.asked_at,
        _REACHED["asked"],
        period_from,
        period_to,
    )
    agreed_filters = _stage_filter(
        SavingsEvent.agreed_at,
        _REACHED["agreed"],
        period_from,
        period_to,
    )
    realized_filters = _stage_filter(
        SavingsEvent.realized_at,
        _REACHED["realized"],
        period_from,
        period_to,
    )
    probable_filters = [
        *identified_filters,
        SavingsEvent.confidence != OpportunityConfidence.VERIFIED.value,
    ]
    verified_identified_filters = [
        *identified_filters,
        SavingsEvent.confidence == OpportunityConfidence.VERIFIED.value,
    ]
    identified_amount = _converted_amount(
        amount_column=SavingsEvent.identified_savings,
        baseline_column=SavingsEvent.identified_at,
        tenant_id=tenant_id,
        base_currency=base_currency,
    )
    agreed_amount = _converted_amount(
        amount_column=SavingsEvent.agreed_savings,
        baseline_column=func.coalesce(SavingsEvent.agreed_at, SavingsEvent.identified_at),
        tenant_id=tenant_id,
        base_currency=base_currency,
    )
    realized_amount = _converted_amount(
        amount_column=SavingsEvent.realized_savings,
        baseline_column=func.coalesce(SavingsEvent.agreed_at, SavingsEvent.identified_at),
        tenant_id=tenant_id,
        base_currency=base_currency,
    )
    # There is no separate asked amount on the ledger row.  The amount
    # identified at the time of the ask is the stage's persisted value.
    stages: dict[str, tuple[SqlValue, SqlValue, list[SqlCondition]]] = {
        "identified": (
            SavingsEvent.identified_savings,
            identified_amount,
            verified_identified_filters,
        ),
        "identified_probable": (
            SavingsEvent.identified_savings,
            identified_amount,
            probable_filters,
        ),
        "asked": (SavingsEvent.identified_savings, identified_amount, asked_filters),
        "agreed": (SavingsEvent.agreed_savings, agreed_amount, agreed_filters),
        "realized": (SavingsEvent.realized_savings, realized_amount, realized_filters),
    }
    counted = ("identified", "asked", "agreed", "realized")
    columns: list[SqlValue] = []
    for name, (raw, converted, filters) in stages.items():
        columns.append(func.coalesce(func.sum(converted).filter(*filters), _ZERO).label(name))
        columns.append(
            func.count().filter(*filters, _unconvertible(raw, converted)).label(f"{name}_missing")
        )
        if name in counted:
            columns.append(func.count().filter(*filters).label(f"{name}_count"))
    bounded = period_from is not None or period_to is not None
    columns.append(
        (
            func.count().filter(not_(_any_stage_in(period_from, period_to)))
            if bounded
            else literal(0)
        ).label("other_periods")
    )
    statement = select(*columns).where(SavingsEvent.tenant_id == tenant_id)
    row = (await session.execute(statement)).mappings().one()
    unavailable = {
        name: _unavailable_reason(base_currency) for name in stages if row[f"{name}_missing"]
    }
    amounts = {name: None if name in unavailable else cast("Decimal", row[name]) for name in stages}
    return SavingsSummary(
        **amounts,
        unavailable=unavailable,
        currency=base_currency,
        period=SavingsPeriod(from_=period_from, to=period_to),
        counts=SavingsStageCounts(**{name: row[f"{name}_count"] for name in counted}),
        other_periods=row["other_periods"],
    )


async def agreed_not_invoiced(session: AsyncSession) -> Decimal | None:
    """Base-currency sum of every event currently at the ``agreed`` stage.

    This is a stage membership, not a difference between funnel sums (which
    can never be compared across periods or stages): an event leaves it the
    moment an invoice realizes it (#268's digest line "agreed but not yet
    invoiced"). None when an amount has no FX rate into the base currency.
    """

    tenant_id = _tenant_id()
    base_currency = await _base_currency(session, tenant_id)
    amount = _converted_amount(
        amount_column=SavingsEvent.agreed_savings,
        baseline_column=func.coalesce(SavingsEvent.agreed_at, SavingsEvent.identified_at),
        tenant_id=tenant_id,
        base_currency=base_currency,
    )
    row = (
        await session.execute(
            select(
                func.coalesce(func.sum(amount), _ZERO),
                func.count().filter(_unconvertible(SavingsEvent.agreed_savings, amount)),
            ).where(
                SavingsEvent.tenant_id == tenant_id,
                SavingsEvent.status == SavingsStage.AGREED.value,
            )
        )
    ).one()
    total, missing = row
    return None if missing else cast("Decimal", total)


def _dimension_columns(
    dimension: Dimension,
    timestamp_column: SqlValue,
) -> tuple[SqlValue, SqlValue, SqlValue, SqlValue]:
    supplier_id = sql_cast(Supplier.id, String)
    item_id = sql_cast(CanonicalItem.id, String)
    if dimension == "supplier":
        return supplier_id, Supplier.name, supplier_id, item_id
    if dimension == "item":
        return item_id, CanonicalItem.name, supplier_id, item_id
    month = func.to_char(timestamp_column, "YYYY-MM")
    return month, month, literal(None, type_=String), literal(None, type_=String)


def _breakdown_stage(  # noqa: PLR0913 -- each SQL stage input is distinct
    *,
    tenant_id: UUID,
    dimension: Dimension,
    stage_name: str,
    amount_column: SqlValue,
    timestamp_column: SqlValue,
    status_values: Sequence[str],
    period_from: date | None,
    period_to: date | None,
    baseline_column: SqlValue,
    base_currency: str,
    confidence: str | None = None,
) -> Select[Any]:
    group_key, group_label, supplier_id, item_id = _dimension_columns(dimension, timestamp_column)
    converted_amount = _converted_amount(
        amount_column=amount_column,
        baseline_column=baseline_column,
        tenant_id=tenant_id,
        base_currency=base_currency,
    )
    filters: list[SqlCondition] = [
        SavingsEvent.tenant_id == tenant_id,
        Supplier.tenant_id == tenant_id,
        CanonicalItem.tenant_id == tenant_id,
        *_stage_filter(timestamp_column, status_values, period_from, period_to),
    ]
    if confidence == "verified":
        filters.append(SavingsEvent.confidence == OpportunityConfidence.VERIFIED.value)
    elif confidence == "probable":
        filters.append(SavingsEvent.confidence != OpportunityConfidence.VERIFIED.value)
    return (
        select(
            sql_cast(group_key, String).label("group_key"),
            sql_cast(group_label, String).label("group_label"),
            sql_cast(supplier_id, String).label("supplier_id"),
            sql_cast(item_id, String).label("item_id"),
            literal(stage_name, type_=String).label("stage"),
            converted_amount.label("amount"),
            sql_cast(_unconvertible(amount_column, converted_amount), Boolean).label(
                "unconvertible"
            ),
        )
        .select_from(SavingsEvent)
        .join(Supplier, Supplier.id == SavingsEvent.supplier_id)
        .join(CanonicalItem, CanonicalItem.id == SavingsEvent.canonical_item_id)
        .where(*filters)
    )


async def by_dimension(
    session: AsyncSession,
    *,
    dimension: Dimension,
    period_from: date | None = None,
    period_to: date | None = None,
) -> SavingsByResponse:
    """Return SQL-grouped stage rows for supplier, item, or month."""

    tenant_id = _tenant_id()
    base_currency = await _base_currency(session, tenant_id)
    selects: list[Select[Any]] = [
        _breakdown_stage(
            tenant_id=tenant_id,
            dimension=dimension,
            stage_name="identified",
            amount_column=SavingsEvent.identified_savings,
            timestamp_column=SavingsEvent.identified_at,
            status_values=_REACHED["identified"],
            period_from=period_from,
            period_to=period_to,
            baseline_column=SavingsEvent.identified_at,
            base_currency=base_currency,
            confidence="verified",
        ),
        _breakdown_stage(
            tenant_id=tenant_id,
            dimension=dimension,
            stage_name="identified_probable",
            amount_column=SavingsEvent.identified_savings,
            timestamp_column=SavingsEvent.identified_at,
            status_values=_REACHED["identified"],
            period_from=period_from,
            period_to=period_to,
            baseline_column=SavingsEvent.identified_at,
            base_currency=base_currency,
            confidence="probable",
        ),
        _breakdown_stage(
            tenant_id=tenant_id,
            dimension=dimension,
            stage_name="asked",
            amount_column=SavingsEvent.identified_savings,
            timestamp_column=SavingsEvent.asked_at,
            status_values=_REACHED["asked"],
            period_from=period_from,
            period_to=period_to,
            baseline_column=SavingsEvent.identified_at,
            base_currency=base_currency,
        ),
        _breakdown_stage(
            tenant_id=tenant_id,
            dimension=dimension,
            stage_name="agreed",
            amount_column=SavingsEvent.agreed_savings,
            timestamp_column=SavingsEvent.agreed_at,
            status_values=_REACHED["agreed"],
            period_from=period_from,
            period_to=period_to,
            baseline_column=func.coalesce(SavingsEvent.agreed_at, SavingsEvent.identified_at),
            base_currency=base_currency,
        ),
        _breakdown_stage(
            tenant_id=tenant_id,
            dimension=dimension,
            stage_name="realized",
            amount_column=SavingsEvent.realized_savings,
            timestamp_column=SavingsEvent.realized_at,
            status_values=_REACHED["realized"],
            period_from=period_from,
            period_to=period_to,
            baseline_column=func.coalesce(SavingsEvent.agreed_at, SavingsEvent.identified_at),
            base_currency=base_currency,
        ),
    ]
    unioned: Any = union_all(*selects).subquery("savings_stages")

    def stage_amount(name: str) -> ColumnElement[Decimal]:
        in_stage = unioned.c.stage == name
        return cast(
            "ColumnElement[Decimal]",
            case(
                (func.bool_or(and_(in_stage, unioned.c.unconvertible)), null()),
                else_=func.coalesce(
                    func.sum(case((in_stage, unioned.c.amount), else_=_ZERO)), _ZERO
                ),
            ).label(name),
        )

    statement = (
        select(
            unioned.c.group_key,
            unioned.c.group_label,
            unioned.c.supplier_id,
            unioned.c.item_id,
            stage_amount("identified"),
            stage_amount("identified_probable"),
            stage_amount("asked"),
            stage_amount("agreed"),
            stage_amount("realized"),
        )
        .group_by(
            unioned.c.group_key,
            unioned.c.group_label,
            unioned.c.supplier_id,
            unioned.c.item_id,
        )
        .order_by(unioned.c.group_key, unioned.c.group_label)
    )
    result_rows = (await session.execute(statement)).mappings().all()
    rows = [
        SavingsByRow(
            key=str(row["group_key"]),
            label=str(row["group_label"]),
            month=str(row["group_key"]) if dimension == "month" else None,
            supplier_id=(None if row["supplier_id"] is None else UUID(str(row["supplier_id"]))),
            item_id=(None if row["item_id"] is None else UUID(str(row["item_id"]))),
            identified=row["identified"],
            identified_probable=row["identified_probable"],
            asked=row["asked"],
            agreed=row["agreed"],
            realized=row["realized"],
        )
        for row in result_rows
    ]
    return SavingsByResponse(
        dimension=dimension,
        currency=base_currency,
        period=SavingsPeriod(from_=period_from, to=period_to),
        rows=rows,
    )


async def events(
    session: AsyncSession,
    *,
    status: SavingsStage | None = None,
    supplier_id: UUID | None = None,
    period_from: date | None = None,
    period_to: date | None = None,
) -> list[SavingsEventRead]:
    """Return flat event rows for the JSON and CSV endpoints.

    With a period, an event is listed when any stage it reached falls inside it:
    the same per-stage dates the summary figures count (#611).
    """

    tenant_id = _tenant_id()
    filters: list[SqlCondition] = [
        SavingsEvent.tenant_id == tenant_id,
        Supplier.tenant_id == tenant_id,
        CanonicalItem.tenant_id == tenant_id,
    ]
    if status is not None:
        filters.append(SavingsEvent.status == status.value)
    if supplier_id is not None:
        filters.append(SavingsEvent.supplier_id == supplier_id)
    if period_from is not None or period_to is not None:
        filters.append(_any_stage_in(period_from, period_to))
    # The price a saving was found at is its opportunity's alternative, the quote line or
    # observation its quote evidence cites, as stored (#797).
    # ponytail: read live, so a later re-normalization of that line shows here; snapshot
    # it on the event in mark_identified if that ever drifts from identified_savings.
    found_observation = aliased(PriceObservation)
    found_price = case(
        (
            Opportunity.kind.in_(_FOUND_AT_ALTERNATIVE),
            func.coalesce(QuoteLine.normalized_unit_price, found_observation.normalized_unit_price),
        ),
    )
    statement = (
        select(
            SavingsEvent.id,
            SavingsEvent.supplier_id,
            Supplier.name.label("supplier_name"),
            SavingsEvent.canonical_item_id.label("item_id"),
            CanonicalItem.name.label("item_name"),
            SavingsEvent.negotiation_id,
            SavingsEvent.status,
            SavingsEvent.confidence,
            SavingsEvent.baseline_date,
            SavingsEvent.baseline_source,
            SavingsEvent.baseline_price,
            found_price.label("found_price"),
            SavingsEvent.target_price,
            SavingsEvent.agreed_price,
            SavingsEvent.realized_price,
            SavingsEvent.quantity,
            SavingsEvent.currency,
            SavingsEvent.identified_savings,
            SavingsEvent.agreed_savings,
            SavingsEvent.realized_savings,
            SavingsEvent.identified_at,
            SavingsEvent.asked_at,
            SavingsEvent.agreed_at,
            SavingsEvent.realized_at,
            SavingsEvent.evidence_ids,
            SavingsEvent.invoice_ids,
            SavingsEvent.approval_id,
            case(
                (Approval.status == ApprovalStatus.AUTO.value, literal("Policy")),
                else_=func.coalesce(AppUser.name, sql_cast(AppUser.email, String)),
            ).label("approved_by"),
        )
        .select_from(SavingsEvent)
        .join(Supplier, Supplier.id == SavingsEvent.supplier_id)
        .join(CanonicalItem, CanonicalItem.id == SavingsEvent.canonical_item_id)
        .outerjoin(
            Approval,
            and_(Approval.id == SavingsEvent.approval_id, Approval.tenant_id == tenant_id),
        )
        .outerjoin(AppUser, AppUser.id == Approval.decided_by)
        .outerjoin(
            Opportunity,
            and_(Opportunity.id == SavingsEvent.opportunity_id, Opportunity.tenant_id == tenant_id),
        )
        .outerjoin(
            QuoteLine,
            and_(
                Opportunity.alternative_type == "quote_line",
                QuoteLine.id == Opportunity.alternative_id,
                QuoteLine.tenant_id == tenant_id,
            ),
        )
        .outerjoin(
            found_observation,
            and_(
                Opportunity.alternative_type == "price_observation",
                found_observation.id == Opportunity.alternative_id,
                found_observation.tenant_id == tenant_id,
            ),
        )
        .where(*filters)
        .order_by(SavingsEvent.created_at, SavingsEvent.id)
    )
    result_rows = (await session.execute(statement)).mappings().all()
    rows = [SavingsEventRead.model_validate({**row, "evidence": []}) for row in result_rows]
    await _attach_evidence(session, rows)
    return rows


async def _observation_reference(
    session: AsyncSession, observation: PriceObservation
) -> tuple[str, date]:
    """The invoice or PO number and date an observation came from, else its own."""

    if observation.source_type == SourceType.INVOICE.value:
        invoice_line = await session.get(InvoiceLine, observation.source_id)
        invoice = await session.get(Invoice, invoice_line.invoice_id) if invoice_line else None
        if invoice is not None:
            return invoice.invoice_number, invoice.issued_at
    if observation.source_type == SourceType.PO.value:
        po_line = await session.get(PurchaseOrderLine, observation.source_id)
        order = await session.get(PurchaseOrder, po_line.purchase_order_id) if po_line else None
        if order is not None:
            return order.po_number, order.ordered_at
    return observation.source_type.replace("_", " ").capitalize(), observation.observed_at.date()


async def _evidence_ref(
    session: AsyncSession, row: SavingsEventRead, link: EvidenceLink, evidence: Evidence
) -> SavingsEvidenceRef | None:
    reference: str
    when: date
    href: str | None
    source_type = EvidenceSourceType(evidence.source_type)
    if source_type is EvidenceSourceType.PRICE_OBSERVATION:
        observation = await session.get(PriceObservation, evidence.source_id)
        if observation is None:
            return None
        reference, when = await _observation_reference(session, observation)
        href = f"/items/{row.item_id}"
    elif source_type is EvidenceSourceType.INVOICE_LINE:
        invoice_line = await session.get(InvoiceLine, evidence.source_id)
        invoice = await session.get(Invoice, invoice_line.invoice_id) if invoice_line else None
        if invoice is None:
            return None
        reference, when = invoice.invoice_number, invoice.issued_at
        href = f"/items/{row.item_id}"
    elif source_type is EvidenceSourceType.NEGOTIATION_MESSAGE:
        message = await session.get(NegotiationMessage, evidence.source_id)
        if message is None:
            return None
        reference = "Supplier email"
        when = (message.sent_at or message.created_at).date()
        href = None if message.negotiation_id is None else f"/negotiations/{message.negotiation_id}"
    elif source_type is EvidenceSourceType.DOCUMENT:
        document = await session.get(Document, evidence.source_id)
        if document is None:
            return None
        reference = document.filename or "Uploaded document"
        when = document.created_at.date()
        href = None if row.negotiation_id is None else f"/negotiations/{row.negotiation_id}"
    else:
        return None
    return SavingsEvidenceRef(
        evidence_id=evidence.id,
        role=EvidenceRole(link.role),
        source_type=source_type,
        reference=reference,
        date=when,
        supplier_name=row.supplier_name,
        href=href,
    )


async def _attach_evidence(session: AsyncSession, rows: list[SavingsEventRead]) -> None:
    """Name, date and link every evidence row behind each event (#610)."""

    by_id = {row.id: row for row in rows}
    if not by_id:
        return
    linked = await session.execute(
        select(EvidenceLink, Evidence)
        .join(Evidence, Evidence.id == EvidenceLink.evidence_id)
        .where(
            EvidenceLink.subject_type == "savings_event",
            EvidenceLink.subject_id.in_(by_id),
        )
        .order_by(EvidenceLink.created_at, EvidenceLink.id)
    )
    # ponytail: a few gets per evidence row; batch them if event lists grow past a screenful.
    for link, evidence in linked.all():
        row = by_id[link.subject_id]
        ref = await _evidence_ref(session, row, link, evidence)
        if ref is not None:
            row.evidence.append(ref)


__all__ = ["by_dimension", "events", "summary"]
