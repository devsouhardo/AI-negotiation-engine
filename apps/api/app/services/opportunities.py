"""Deterministic opportunity detection, persistence and reconciliation.

Wires the closed detector rules (#237 cheaper-quote, #238 anomaly and
contract breach) to real quote and price-observation rows, builds the
evidence chain (#235) and upserts opportunity rows without duplicates.
Detectors never run on request (CLAUDE.md rule 2, issue #241 Don't) --
only the scan job (``app/jobs/scan_opportunities.py``) calls this module.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.enums import LineType
from app.models.evidence import EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.price_observation import PriceObservation, SourceType
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewKind
from app.models.supplier import Supplier
from app.models.tenant_settings import TenantSettings
from app.rules import detect_anomaly, detect_cheaper
from app.rules.baseline import Baseline, ObservationView
from app.rules.compare import Candidate, Comparable, ComparePolicy, can_compare
from app.rules.confidence import assess
from app.rules.display import price
from app.rules.types import Assumption, NormalizedPrice, Unresolved
from app.services import baseline as baseline_service
from app.services import evidence as evidence_service
from app.services import savings as savings_service
from app.services.audit import Actor, audit, snapshot
from app.services.review import route_to_review

__all__ = ["Detected", "reconcile", "run_detectors", "scan_item", "title_for", "upsert"]

_TRAILING_DAYS = 365
_ANOMALY_KIND_MAP = {"price_anomaly": "anomaly", "contract_breach": "contract_breach"}


@dataclass(frozen=True, slots=True)
class Detected:
    """One deterministic opportunity proposal, ready to persist."""

    kind: str
    canonical_item_id: UUID
    supplier_id: UUID
    baseline_observation_id: UUID
    alternative_type: str
    alternative_id: UUID
    identified_savings: Decimal
    currency: str
    annual_volume: Decimal
    confidence: str
    calc_text: str
    assumptions: tuple[str, ...]
    constraint_id: UUID | None = None

    @property
    def dedupe_key(self) -> str:
        return (
            f"{self.kind}:{self.canonical_item_id}:{self.supplier_id}:"
            f"{self.alternative_type}:{self.alternative_id}"
        )


@dataclass(frozen=True, slots=True)
class _View:
    """``ObservationView``'s shape plus the supplier field #238's detectors read.

    ``app.rules.baseline.ObservationView`` predates anomaly detection; the
    detector functions accept this structurally and are called through an
    explicit ``cast`` back to ``ObservationView``, matching #238's own tests.
    """

    id: UUID
    supplier_id: UUID
    source_type: str
    observed_at: date
    paid: bool
    site_id: UUID | None
    item_pack_id: UUID | None
    normalized_unit_price: Decimal | None
    normalization_status: str
    currency: str


def title_for(kind: str, item_name: str, supplier_name: str) -> str:
    """A deterministic, human-readable title for one opportunity row."""

    if kind == "cheaper_quote":
        return f"Switch {item_name} to {supplier_name}"
    if kind == "contract_breach":
        return f"{supplier_name} breached the price cap on {item_name}"
    if kind == "anomaly":
        return f"{item_name} price increased from {supplier_name}"
    if kind == "consolidation":
        return f"Consolidate {item_name} purchases with {supplier_name}"
    if kind == "terms":
        return f"Improve payment terms with {supplier_name} on {item_name}"
    return f"{item_name} opportunity with {supplier_name}"


async def _annual_volume(
    session: AsyncSession, tenant_id: UUID, canonical_item_id: UUID, as_of: datetime
) -> Decimal:
    """Sum genuinely invoice-backed quantities over the trailing 12 months."""

    window_start = as_of - timedelta(days=_TRAILING_DAYS)
    total = await session.scalar(
        select(func.coalesce(func.sum(PriceObservation.quantity), 0))
        .select_from(PriceObservation)
        .join(InvoiceLine, InvoiceLine.id == PriceObservation.source_id)
        .where(
            PriceObservation.tenant_id == tenant_id,
            PriceObservation.canonical_item_id == canonical_item_id,
            PriceObservation.source_type == SourceType.INVOICE.value,
            PriceObservation.observed_at >= window_start,
            PriceObservation.observed_at <= as_of,
        )
    )
    return Decimal(total or 0)


async def _observation_views(
    session: AsyncSession, tenant_id: UUID, canonical_item_id: UUID
) -> list[_View]:
    rows = (
        await session.execute(
            select(PriceObservation, Invoice.paid_at)
            .outerjoin(InvoiceLine, InvoiceLine.id == PriceObservation.source_id)
            .outerjoin(Invoice, Invoice.id == InvoiceLine.invoice_id)
            .where(
                PriceObservation.tenant_id == tenant_id,
                PriceObservation.canonical_item_id == canonical_item_id,
            )
        )
    ).all()
    return [
        _View(
            id=observation.id,
            supplier_id=observation.supplier_id,
            source_type=observation.source_type,
            observed_at=observation.observed_at.date(),
            paid=paid_at is not None,
            site_id=observation.site_id,
            item_pack_id=observation.item_pack_id,
            normalized_unit_price=observation.normalized_unit_price,
            normalization_status=observation.normalization_status,
            currency=observation.currency,
        )
        for observation, paid_at in rows
    ]


async def _latest_quote_per_supplier(
    session: AsyncSession, canonical_item_id: UUID
) -> list[tuple[Supplier, QuoteLine]]:
    """Every supplier's latest quote line for one item, across whichever RFQs."""

    rows = (
        await session.execute(
            select(QuoteLine, Supplier)
            .join(SupplierQuote, SupplierQuote.id == QuoteLine.supplier_quote_id)
            .join(Supplier, Supplier.id == SupplierQuote.supplier_id)
            .where(
                QuoteLine.canonical_item_id == canonical_item_id,
                QuoteLine.line_type == LineType.GOODS.value,
            )
            .order_by(SupplierQuote.supplier_id, SupplierQuote.quoted_at.desc())
        )
    ).all()
    latest: dict[UUID, tuple[Supplier, QuoteLine]] = {}
    for quote_line, supplier in rows:
        latest.setdefault(supplier.id, (supplier, quote_line))
    return list(latest.values())


def _quote_candidate(row: QuoteLine, base_currency: str) -> Candidate:
    """Rebuild the shape ``can_compare`` needs from what normalization stored.

    ``normalized_unit_price`` is already converted to the tenant's base
    currency by the normalize job (#231); ``row.currency`` is the raw
    supplier currency the quote was written in, not the currency the
    landed price is expressed in.
    """

    if row.normalization_status == "normalized" and row.normalized_unit_price is not None:
        assumptions = tuple(
            Assumption(code=item["code"], detail=item["detail"]) for item in row.assumptions
        )
        normalized: NormalizedPrice | Unresolved = NormalizedPrice(
            unit_price_ex_tax=Decimal("0"),
            freight_per_unit=Decimal("0"),
            discount_per_unit=Decimal("0"),
            landed_unit_price=row.normalized_unit_price,
            currency=base_currency,
            fx_rate=row.fx_rate if row.fx_rate is not None else Decimal("1"),
            fx_rate_date=(
                row.fx_rate_date if row.fx_rate_date is not None else datetime.now(UTC).date()
            ),
            fx_source="stored",
            assumptions=assumptions,
        )
    else:
        normalized = Unresolved(reasons=tuple(row.unresolved_reasons))
    return Candidate(
        normalized=normalized,
        quantity_tier=(row.min_quantity or Decimal("0"), None),
        incoterm=row.incoterm,
        site_id=None if row.site_id is None else str(row.site_id),
    )


async def _cheaper_quote(
    session: AsyncSession,
    tenant_id: UUID,
    item: CanonicalItem,
    baseline: Baseline,
    annual_volume: Decimal,
) -> list[Detected]:
    settings = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    compare_across_sites = settings is not None and settings.compare_across_sites

    baseline_observation = await session.get(PriceObservation, baseline.observation_id)
    if baseline_observation is None:
        return []

    baseline_candidate = Candidate(
        normalized=NormalizedPrice(
            unit_price_ex_tax=Decimal("0"),
            freight_per_unit=Decimal("0"),
            discount_per_unit=Decimal("0"),
            landed_unit_price=baseline.price,
            currency=baseline.currency,
            fx_rate=Decimal("1"),
            fx_rate_date=datetime.now(UTC).date(),
            fx_source="stored",
            assumptions=(),
        ),
        quantity_tier=(Decimal("0"), None),
        incoterm=baseline_observation.incoterm,
        site_id=(
            None if baseline_observation.site_id is None else str(baseline_observation.site_id)
        ),
    )
    policy = ComparePolicy(
        typical_order_quantity=baseline_observation.quantity or Decimal("0"),
        compare_across_sites=compare_across_sites,
    )

    candidates: list[detect_cheaper.QuoteCandidate] = []
    for supplier, row in await _latest_quote_per_supplier(session, item.id):
        # Re-quoting the baseline's own supplier is not a switching
        # opportunity (mirrors services.comparison._best, #233).
        if supplier.id == baseline_observation.supplier_id:
            continue
        if row.normalization_status == "pending":
            continue

        comparison = can_compare(
            _quote_candidate(row, baseline.currency), baseline_candidate, policy
        )
        confidence = assess(comparison, evidence_complete=not row.stale)
        assumptions = (
            tuple(assumption.code for assumption in comparison.assumptions)
            if isinstance(comparison, Comparable)
            else ()
        )
        candidates.append(
            detect_cheaper.QuoteCandidate(
                quote_line_id=row.id,
                supplier_id=supplier.id,
                supplier_quote_id=row.supplier_quote_id,
                landed_unit_price=row.normalized_unit_price,
                currency=baseline.currency,
                confidence=confidence.value,
                comparison=comparison,
                assumptions=assumptions,
            )
        )

    detect_result = detect_cheaper.detect(baseline, candidates, annual_volume=annual_volume)
    return [
        Detected(
            kind="cheaper_quote",
            canonical_item_id=item.id,
            supplier_id=proposal.supplier_id,
            baseline_observation_id=proposal.baseline_observation_id,
            alternative_type=proposal.alternative_type,
            alternative_id=proposal.alternative_id,
            identified_savings=proposal.identified_savings,
            currency=proposal.currency,
            annual_volume=proposal.annual_volume,
            confidence=proposal.confidence,
            calc_text=proposal.calc_text,
            assumptions=proposal.assumptions,
        )
        for proposal in detect_result.proposals
    ]


async def _price_cap(
    session: AsyncSession, tenant_id: UUID, supplier_id: UUID
) -> detect_anomaly.PriceAdjustmentCap | None:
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
    row = (
        await session.execute(
            select(ContractConstraint, Contract)
            .join(Contract, Contract.id == ContractConstraint.contract_id)
            .where(
                ContractConstraint.tenant_id == tenant_id,
                ContractConstraint.kind == ConstraintKind.PRICE_ADJUSTMENT.value,
                ContractConstraint.needs_review.is_(False),
                Contract.supplier_id == supplier_id,
                ~dates_need_review,
            )
            .order_by(Contract.effective_at.desc())
        )
    ).first()
    if row is None:
        return None
    constraint, contract = row
    cap_pct_raw = constraint.value.get("cap_pct")
    if cap_pct_raw is None:
        return None
    return detect_anomaly.PriceAdjustmentCap(
        constraint_id=constraint.id,
        contract_id=contract.id,
        max_pct=Decimal(str(cap_pct_raw)) * Decimal(100),
        basis="annual",
        clause_text=constraint.clause_text,
        page=constraint.page,
        effective_at=contract.effective_at,
        expires_at=contract.expires_at,
    )


def _from_anomaly(canonical_item_id: UUID, proposal: detect_anomaly.AnomalyProposal) -> Detected:
    return Detected(
        kind=_ANOMALY_KIND_MAP[proposal.kind],
        canonical_item_id=canonical_item_id,
        supplier_id=proposal.supplier_id,
        baseline_observation_id=proposal.baseline_observation_id,
        alternative_type=proposal.alternative_type,
        alternative_id=proposal.alternative_id,
        identified_savings=proposal.identified_savings,
        currency=proposal.currency,
        annual_volume=proposal.annual_volume,
        confidence=proposal.confidence,
        calc_text=proposal.calc_text,
        assumptions=(),
        constraint_id=proposal.constraint_id,
    )


async def _anomaly_and_breach(
    session: AsyncSession,
    tenant_id: UUID,
    item: CanonicalItem,
    as_of: date,
    annual_volume: Decimal,
) -> list[Detected]:
    views = await _observation_views(session, tenant_id, item.id)
    if not views:
        return []
    typed_views = cast("list[ObservationView]", views)

    detected: list[Detected] = []
    for supplier_id in {view.supplier_id for view in views}:
        history = detect_anomaly.vs_history(
            typed_views, supplier_id=supplier_id, as_of=as_of, annual_volume=annual_volume
        )
        if history is not None:
            detected.append(_from_anomaly(item.id, history))

        cap = await _price_cap(session, tenant_id, supplier_id)
        if cap is not None:
            breach = detect_anomaly.vs_contract_cap(
                typed_views, cap, supplier_id=supplier_id, as_of=as_of, annual_volume=annual_volume
            )
            if breach is not None:
                detected.append(_from_anomaly(item.id, breach))
    return detected


async def run_detectors(session: AsyncSession, item: CanonicalItem) -> list[Detected]:
    """Run every #241-scope detector for one canonical item.

    Only ``Comparable``/eligible inputs ever reach this far -- a blocked
    comparison never becomes a proposal (that's #237/#238's own contract),
    so nothing here can produce an opportunity from a ``Blocked`` result.
    """

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("run_detectors requires tenant context")

    as_of = datetime.now(UTC)
    annual_volume = await _annual_volume(session, tenant_id, item.id, as_of)

    detected: list[Detected] = []
    baseline_result = await baseline_service.for_item(session, item.id, None, as_of.date())
    if isinstance(baseline_result, Baseline):
        detected.extend(
            await _cheaper_quote(session, tenant_id, item, baseline_result, annual_volume)
        )
    detected.extend(
        await _anomaly_and_breach(session, tenant_id, item, as_of.date(), annual_volume)
    )

    # A zero trailing-volume item has nothing to size a saving against; a $0
    # "opportunity" would be noise, not a finding worth a human's attention.
    return [d for d in detected if d.identified_savings > 0]


def _observation_text(observation: PriceObservation) -> str:
    return (
        f"{price(observation.quoted_price)} {observation.currency} per {observation.quoted_unit}, "
        f"observed {observation.observed_at:%Y-%m-%d}"
    )


async def _alternative_text(
    session: AsyncSession, source_type: EvidenceSourceType, alternative_id: UUID
) -> str | None:
    if source_type is EvidenceSourceType.QUOTE_LINE:
        quote_line = await session.get(QuoteLine, alternative_id)
        if quote_line is None:
            return None
        return (
            f"{quote_line.supplier_description}: {price(quote_line.quoted_price)} "
            f"{quote_line.currency} per {quote_line.quoted_unit}"
        )
    observation = await session.get(PriceObservation, alternative_id)
    return None if observation is None else _observation_text(observation)


async def _build_evidence_chain(
    session: AsyncSession, opportunity: Opportunity, detected: Detected, *, actor: Actor | None
) -> None:
    """Baseline, quote, contract, assumption, calc -- built once, at creation."""

    baseline_observation = await session.get(PriceObservation, detected.baseline_observation_id)
    if baseline_observation is not None:
        baseline_evidence = await evidence_service.create(
            session,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=baseline_observation.id,
            quoted_text=_observation_text(baseline_observation),
            actor=actor,
        )
        await evidence_service.link(
            session,
            subject_type=EvidenceSubjectType.OPPORTUNITY,
            subject_id=opportunity.id,
            evidence_id=baseline_evidence.id,
            role=EvidenceRole.BASELINE,
            actor=actor,
        )

    alternative_source_type = (
        EvidenceSourceType.QUOTE_LINE
        if detected.alternative_type == "quote_line"
        else EvidenceSourceType.PRICE_OBSERVATION
    )
    alternative_text = await _alternative_text(
        session, alternative_source_type, detected.alternative_id
    )
    if alternative_text is not None:
        quote_evidence = await evidence_service.create(
            session,
            source_type=alternative_source_type,
            source_id=detected.alternative_id,
            quoted_text=alternative_text,
            actor=actor,
        )
        await evidence_service.link(
            session,
            subject_type=EvidenceSubjectType.OPPORTUNITY,
            subject_id=opportunity.id,
            evidence_id=quote_evidence.id,
            role=EvidenceRole.QUOTE,
            actor=actor,
        )

        for index, code in enumerate(detected.assumptions):
            assumption_evidence = await evidence_service.create(
                session,
                source_type=alternative_source_type,
                source_id=detected.alternative_id,
                quoted_text=code,
                actor=actor,
            )
            await evidence_service.link(
                session,
                subject_type=EvidenceSubjectType.OPPORTUNITY,
                subject_id=opportunity.id,
                evidence_id=assumption_evidence.id,
                role=EvidenceRole.ASSUMPTION,
                ordinal=index,
                actor=actor,
            )

        calc_evidence = await evidence_service.create(
            session,
            source_type=alternative_source_type,
            source_id=detected.alternative_id,
            quoted_text=detected.calc_text,
            actor=actor,
        )
        await evidence_service.link(
            session,
            subject_type=EvidenceSubjectType.OPPORTUNITY,
            subject_id=opportunity.id,
            evidence_id=calc_evidence.id,
            role=EvidenceRole.CALC,
            actor=actor,
        )

    if detected.constraint_id is not None:
        constraint = await session.get(ContractConstraint, detected.constraint_id)
        if constraint is not None:
            contract_evidence = await evidence_service.create(
                session,
                source_type=EvidenceSourceType.CONTRACT_CONSTRAINT,
                source_id=constraint.id,
                quoted_text=constraint.clause_text,
                actor=actor,
            )
            await evidence_service.link(
                session,
                subject_type=EvidenceSubjectType.OPPORTUNITY,
                subject_id=opportunity.id,
                evidence_id=contract_evidence.id,
                role=EvidenceRole.CONTRACT,
                actor=actor,
            )


async def upsert(
    session: AsyncSession, detected: Detected, *, actor: Actor | None = None
) -> Opportunity:
    """Create an opportunity, or update an existing one's savings in place."""

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("upsert requires tenant context")

    now = datetime.now(UTC)
    existing = await session.scalar(
        select(Opportunity).where(
            Opportunity.tenant_id == tenant_id, Opportunity.dedupe_key == detected.dedupe_key
        )
    )
    if existing is not None:
        before = snapshot(existing)
        existing.identified_savings = detected.identified_savings
        existing.confidence = detected.confidence
        existing.currency = detected.currency
        existing.annual_volume = detected.annual_volume
        existing.baseline_observation_id = detected.baseline_observation_id
        existing.last_scanned_at = now
        await session.flush()
        await session.refresh(existing)
        await audit(
            session,
            action="opportunity.rescan",
            entity_type="opportunity",
            entity_id=existing.id,
            before=cast("dict[str, object]", before),
            after=cast("dict[str, object]", snapshot(existing)),
            actor=actor,
        )
        return existing

    opportunity = Opportunity.new(
        tenant_id=tenant_id,
        kind=detected.kind,
        canonical_item_id=detected.canonical_item_id,
        supplier_id=detected.supplier_id,
        baseline_observation_id=detected.baseline_observation_id,
        alternative_type=detected.alternative_type,
        alternative_id=detected.alternative_id,
        confidence=detected.confidence,
        identified_savings=detected.identified_savings,
        currency=detected.currency,
        annual_volume=detected.annual_volume,
        dedupe_key=detected.dedupe_key,
        last_scanned_at=now,
    )
    session.add(opportunity)
    await session.flush()
    await audit(
        session,
        action="opportunity.create",
        entity_type="opportunity",
        entity_id=opportunity.id,
        after=cast("dict[str, object]", snapshot(opportunity)),
        actor=actor,
    )
    # #264: identified_savings is computed once, right here, and never
    # recomputed -- a later rescan only updates the opportunity row above,
    # never this savings event.
    await savings_service.mark_identified(session, opportunity, actor=actor)
    await _build_evidence_chain(session, opportunity, detected, actor=actor)
    return opportunity


async def _flag_baseline_changed(
    session: AsyncSession, opportunity: Opportunity, now: datetime, *, actor: Actor | None
) -> None:
    before = snapshot(opportunity)
    opportunity.baseline_changed_at = now
    opportunity.last_scanned_at = now
    await session.flush()
    await session.refresh(opportunity)
    await audit(
        session,
        action="opportunity.baseline_changed",
        entity_type="opportunity",
        entity_id=opportunity.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(opportunity)),
        actor=actor,
    )
    await route_to_review(
        session,
        kind=ReviewKind.BASELINE_CHANGED.value,
        subject_type="opportunity",
        subject_id=opportunity.id,
        reason="Baseline changed: the saving this negotiation was opened on no longer holds",
    )


async def reconcile(
    session: AsyncSession,
    item: CanonicalItem,
    detected: list[Detected],
    *,
    actor: Actor | None = None,
) -> list[Opportunity]:
    """Upsert every freshly detected opportunity, then dismiss stale open ones.

    A stale negotiating one is never dismissed: it is flagged baseline-changed
    for the buyer to acknowledge, since its saving no longer holds (#623).
    """

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("reconcile requires tenant context")

    opportunities = [await upsert(session, one, actor=actor) for one in detected]

    fresh_keys = {one.dedupe_key for one in detected}
    now = datetime.now(UTC)
    stale = (
        await session.scalars(
            select(Opportunity).where(
                Opportunity.tenant_id == tenant_id,
                Opportunity.canonical_item_id == item.id,
                Opportunity.status.in_(
                    (OpportunityStatus.OPEN.value, OpportunityStatus.NEGOTIATING.value)
                ),
                Opportunity.baseline_changed_at.is_(None),
                Opportunity.dedupe_key.not_in(fresh_keys),
            )
        )
    ).all()
    for opportunity in stale:
        if opportunity.status == OpportunityStatus.NEGOTIATING.value:
            await _flag_baseline_changed(session, opportunity, now, actor=actor)
            continue
        before = snapshot(opportunity)
        opportunity.status = OpportunityStatus.DISMISSED.value
        opportunity.dismiss_reason = "no_longer_applicable"
        opportunity.last_scanned_at = now
        await session.flush()
        await session.refresh(opportunity)
        await audit(
            session,
            action="opportunity.auto_dismiss",
            entity_type="opportunity",
            entity_id=opportunity.id,
            before=cast("dict[str, object]", before),
            after=cast("dict[str, object]", snapshot(opportunity)),
            actor=actor,
        )
    return opportunities


async def scan_item(
    session: AsyncSession, item: CanonicalItem, *, actor: Actor | None = None
) -> list[Opportunity]:
    """Detect and persist opportunities for one canonical item."""

    detected = await run_detectors(session, item)
    return await reconcile(session, item, detected, actor=actor)
