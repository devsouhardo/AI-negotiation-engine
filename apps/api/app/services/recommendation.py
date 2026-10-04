"""Gather an item's recommendation inputs, run the pure rule, keep the latest row.

Candidates come from the comparison service (#233), so a price that screen
refuses to compare is never ranked here either. The baseline's supplier is
the incumbent: its candidate price is what the buyer actually pays today (the
baseline observation), not its own re-quote, which mirrors the comparison's
rule that re-quoting yourself is not a switching opportunity. Scores are the
stored supplier scores (#215, v2 here), the floor is the negotiation policy's
``min_supplier_score``, and constraints are read from active contracts (#244).
"""

import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.models.contract import ConstraintKind, Contract
from app.models.enums import LineType
from app.models.invoice import Invoice, InvoiceLine
from app.models.negotiation_policy import NegotiationPolicy
from app.models.price_observation import PriceObservation
from app.models.quote import QuoteLine, SupplierQuote
from app.models.recommendation import Recommendation as RecommendationRow
from app.models.supplier import Supplier
from app.models.supplier_score import supplier_score_history
from app.rules.confidence import Confidence
from app.rules.recommend import (
    Candidate,
    Clause,
    Constraints,
    Reason,
    Recommendation,
    RecommendPolicy,
    commitment_period_start,
    recommend,
)
from app.schemas.compare import CompareSupplier, Comparison
from app.schemas.recommendation import (
    ItemRecommendation,
    RecommendationCandidate,
    RecommendationEvidence,
    RecommendationReason,
)
from app.services.audit import audit
from app.services.comparison import compare

_DEFAULT_MIN_SUPPLIER_SCORE = Decimal("60")


def _require_tenant() -> UUID:
    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("recommendation requires tenant context")
    return tenant_id


async def _latest_quote_lines(session: AsyncSession, canonical_item_id: UUID) -> dict[UUID, UUID]:
    """Each supplier's latest goods quote line id for the item (the compared row)."""

    rows = (
        await session.execute(
            select(SupplierQuote.supplier_id, QuoteLine.id)
            .join(SupplierQuote, SupplierQuote.id == QuoteLine.supplier_quote_id)
            .where(
                QuoteLine.canonical_item_id == canonical_item_id,
                QuoteLine.line_type == LineType.GOODS.value,
            )
            .order_by(SupplierQuote.supplier_id, SupplierQuote.quoted_at.desc())
        )
    ).all()
    latest: dict[UUID, UUID] = {}
    for supplier_id, line_id in rows:
        latest.setdefault(supplier_id, line_id)
    return latest


async def _score_components(
    session: AsyncSession, supplier_ids: Iterable[UUID]
) -> dict[UUID, dict[str, int | None]]:
    rows = (
        await session.execute(
            select(supplier_score_history.c.supplier_id, supplier_score_history.c.components)
            .where(supplier_score_history.c.supplier_id.in_(list(supplier_ids)))
            .order_by(
                supplier_score_history.c.supplier_id, supplier_score_history.c.scored_at.desc()
            )
        )
    ).all()
    latest: dict[UUID, dict[str, int | None]] = {}
    for supplier_id, components in rows:
        latest.setdefault(supplier_id, dict(components))
    return latest


async def _period_spend(
    session: AsyncSession, supplier_id: UUID, currency: str, start: date, today: date
) -> Decimal:
    total = await session.scalar(
        select(func.coalesce(func.sum(InvoiceLine.quantity * InvoiceLine.unit_price), 0))
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .where(
            Invoice.supplier_id == supplier_id,
            Invoice.currency == currency,
            Invoice.issued_at >= start,
            Invoice.issued_at <= today,
        )
    )
    return Decimal(total or 0)


def _clause(constraint_id: UUID, clause_text: str, clause_ref: str | None) -> Clause:
    return Clause(constraint_id=constraint_id, clause_text=clause_text, clause_ref=clause_ref)


async def _constraints(
    session: AsyncSession, supplier_ids: Iterable[UUID], today: date
) -> dict[UUID, Constraints]:
    """Exclusivity and unmet minimum-volume clauses from contracts active today."""

    contracts = (
        await session.scalars(
            select(Contract)
            .where(
                Contract.supplier_id.in_(list(supplier_ids)),
                Contract.effective_at <= today,
                or_(Contract.expires_at.is_(None), Contract.expires_at >= today),
            )
            .order_by(Contract.supplier_id, Contract.effective_at)
        )
    ).all()
    result: dict[UUID, Constraints] = {}
    for contract in contracts:
        exclusivity: Clause | None = None
        min_volume_unmet: Clause | None = None
        for constraint in contract.constraints:
            value = constraint.value
            if constraint.kind == ConstraintKind.EXCLUSIVITY and value.get("exclusive") is True:
                exclusivity = _clause(constraint.id, constraint.clause_text, constraint.clause_ref)
            elif constraint.kind == ConstraintKind.MIN_VOLUME:
                amount = value.get("amount")
                currency = value.get("currency")
                period = value.get("period")
                if amount is None or not isinstance(currency, str) or not isinstance(period, str):
                    continue
                start = commitment_period_start(contract.effective_at, period, today)
                spend = await _period_spend(session, contract.supplier_id, currency, start, today)
                if spend < Decimal(str(amount)):
                    min_volume_unmet = _clause(
                        constraint.id, constraint.clause_text, constraint.clause_ref
                    )
        previous = result.get(contract.supplier_id, Constraints())
        result[contract.supplier_id] = Constraints(
            exclusivity=exclusivity or previous.exclusivity,
            min_volume_unmet=min_volume_unmet or previous.min_volume_unmet,
        )
    return result


async def _min_supplier_score(session: AsyncSession, tenant_id: UUID) -> Decimal:
    value = await session.scalar(
        select(NegotiationPolicy.min_supplier_score).where(NegotiationPolicy.tenant_id == tenant_id)
    )
    return _DEFAULT_MIN_SUPPLIER_SCORE if value is None else Decimal(value)


def _supplier_view(names: dict[UUID, str], supplier_id: UUID) -> CompareSupplier:
    return CompareSupplier(id=supplier_id, name=names.get(supplier_id, ""))


def _reason_view(reason: Reason, names: dict[UUID, str]) -> RecommendationReason:
    clause = reason.clause
    return RecommendationReason(
        code=reason.code.value,
        supplier=_supplier_view(names, reason.supplier_id),
        text=reason.text,
        clause_text=None if clause is None else clause.clause_text,
        clause_ref=None if clause is None else clause.clause_ref,
        evidence=None
        if clause is None
        else RecommendationEvidence(
            source_type="contract_constraint", source_id=clause.constraint_id
        ),
    )


async def _candidates(
    session: AsyncSession, comparison: Comparison, canonical_item_id: UUID, today: date
) -> tuple[list[Candidate], list[RecommendationCandidate], dict[UUID, str]]:
    baseline = comparison.baseline
    incumbent_id = None if baseline is None else baseline.supplier.id
    quote_lines = await _latest_quote_lines(session, canonical_item_id)

    # (supplier, landed, confidence, evidence, incumbent) in display order.
    entries: list[tuple[CompareSupplier, Decimal | None, str, RecommendationEvidence, bool]] = []
    if baseline is not None:
        observation_confidence = await session.scalar(
            select(PriceObservation.confidence).where(
                PriceObservation.id == baseline.observation_id
            )
        )
        entries.append(
            (
                baseline.supplier,
                baseline.price,
                observation_confidence or Confidence.VERIFIED.value,
                RecommendationEvidence(
                    source_type="price_observation", source_id=baseline.observation_id
                ),
                True,
            )
        )
    for row in comparison.rows:
        if row.supplier.id == incumbent_id or row.supplier.id not in quote_lines:
            continue
        entries.append(
            (
                row.supplier,
                None if row.normalized is None else row.normalized.landed_unit_price,
                row.confidence or Confidence.UNVERIFIED.value,
                RecommendationEvidence(
                    source_type="quote_line", source_id=quote_lines[row.supplier.id]
                ),
                False,
            )
        )

    supplier_ids = [supplier.id for supplier, *_ in entries]
    scores = {
        supplier.id: supplier.score
        for supplier in (
            await session.scalars(select(Supplier).where(Supplier.id.in_(supplier_ids)))
        ).all()
    }
    components = await _score_components(session, supplier_ids)
    constraints = await _constraints(session, supplier_ids, today)

    rule_candidates: list[Candidate] = []
    views: list[RecommendationCandidate] = []
    for supplier, landed, confidence, evidence, incumbent in entries:
        score = scores.get(supplier.id)
        rule_candidates.append(
            Candidate(
                supplier_id=supplier.id,
                supplier_name=supplier.name,
                landed=landed,
                confidence=confidence,
                score=score,
                constraints=constraints.get(supplier.id, Constraints()),
            )
        )
        views.append(
            RecommendationCandidate(
                supplier=supplier,
                incumbent=incumbent,
                landed_unit_price=landed,
                confidence=confidence,
                score=score,
                score_components=components.get(supplier.id, {}),
                evidence=evidence,
            )
        )
    names = {supplier.id: supplier.name for supplier, *_ in entries}
    return rule_candidates, views, names


def _inputs_hash(payload: dict[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _render(  # noqa: PLR0913 -- one view needs the rule result and all its context
    canonical_item_id: UUID,
    result: Recommendation,
    *,
    views: list[RecommendationCandidate],
    names: dict[UUID, str],
    currency: str,
    min_supplier_score: Decimal,
    computed_at: datetime,
    inputs_hash: str,
) -> ItemRecommendation:
    by_supplier = {view.supplier.id: view for view in views}
    chosen = None if result.supplier_id is None else by_supplier[result.supplier_id]
    return ItemRecommendation(
        canonical_item_id=canonical_item_id,
        status=result.status,
        supplier=None if chosen is None else chosen.supplier,
        landed_unit_price=None if chosen is None else chosen.landed_unit_price,
        currency=currency,
        reasons=[_reason_view(reason, names) for reason in result.reasons],
        alternatives=[by_supplier[alt.supplier_id] for alt in result.alternatives],
        blocked_by_constraints=[
            _reason_view(reason, names) for reason in result.blocked_by_constraints
        ],
        candidates=views,
        min_supplier_score=min_supplier_score,
        computed_at=computed_at,
        inputs_hash=inputs_hash,
    )


async def refresh(session: AsyncSession, canonical_item_id: UUID) -> ItemRecommendation:
    """Recompute the item's recommendation; rewrite the stored row only on change."""

    tenant_id = _require_tenant()
    comparison = await compare(session, canonical_item_id=canonical_item_id)
    today = datetime.now(UTC).date()
    candidates, views, names = await _candidates(session, comparison, canonical_item_id, today)
    min_score = await _min_supplier_score(session, tenant_id)
    result = recommend(canonical_item_id, candidates, RecommendPolicy(min_supplier_score=min_score))
    inputs_hash = _inputs_hash(
        {
            "candidates": [view.model_dump(mode="json") for view in views],
            "constraints": [
                [reason.code.value, str(reason.supplier_id), str(reason.clause.constraint_id)]
                for reason in result.reasons
                if reason.clause is not None
            ],
            "min_supplier_score": str(min_score),
            "currency": comparison.currency,
        }
    )

    row = await session.scalar(
        select(RecommendationRow).where(RecommendationRow.canonical_item_id == canonical_item_id)
    )
    if row is not None and row.inputs_hash == inputs_hash:
        return _from_row(row)

    now = datetime.now(UTC)
    payload = _render(
        canonical_item_id,
        result,
        views=views,
        names=names,
        currency=comparison.currency,
        min_supplier_score=min_score,
        computed_at=now,
        inputs_hash=inputs_hash,
    )
    stored = payload.model_dump(mode="json", exclude={"computed_at", "inputs_hash"})
    before: dict[str, object] | None = (
        None if row is None else {"status": row.status, "supplier_id": row.supplier_id}
    )
    if row is None:
        row = RecommendationRow.new(
            tenant_id=tenant_id,
            canonical_item_id=canonical_item_id,
            status=result.status,
            supplier_id=result.supplier_id,
            result=stored,
            inputs_hash=inputs_hash,
            computed_at=now,
        )
        session.add(row)
    else:
        row.status = result.status
        row.supplier_id = result.supplier_id
        row.result = stored
        row.inputs_hash = inputs_hash
        row.computed_at = now
    await session.flush()
    await audit(
        session,
        action="recommendation.computed",
        entity_type="canonical_item",
        entity_id=canonical_item_id,
        before=before,
        after={
            "status": result.status,
            "supplier_id": result.supplier_id,
            "reasons": [reason.code.value for reason in result.reasons],
            "inputs_hash": inputs_hash,
        },
    )
    return payload


def _from_row(row: RecommendationRow) -> ItemRecommendation:
    return ItemRecommendation.model_validate(
        {**row.result, "computed_at": row.computed_at, "inputs_hash": row.inputs_hash}
    )


__all__ = ["refresh"]
