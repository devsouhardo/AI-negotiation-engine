"""Opportunity list, detail with evidence chain, and dismiss."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require
from app.auth.permissions import Permission
from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import Conflict, NotFound
from app.models.evidence import EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.negotiation_policy import NegotiationPolicy
from app.models.opportunity import (
    Opportunity,
    OpportunityConfidence,
    OpportunityKind,
    OpportunityStatus,
)
from app.models.supplier import Supplier
from app.rules.policy import SupplierFacts, evaluate_supplier
from app.schemas.evidence import EvidenceItemOut
from app.schemas.opportunity import (
    OpportunityDetailOut,
    OpportunityDismiss,
    OpportunityItemOut,
    OpportunityOut,
    OpportunityPage,
    OpportunitySupplierOut,
)
from app.services.audit import audit, snapshot
from app.services.evidence import build_chain
from app.services.opportunities import title_for
from app.services.policy import get_or_create_policy

router = APIRouter(prefix="/opportunities", tags=["opportunities"])


def _display_score(score: object) -> str:
    return str(score).rstrip("0").rstrip(".")


def _negotiation_eligibility(
    supplier: Supplier, policy: NegotiationPolicy
) -> tuple[bool, str | None]:
    result = evaluate_supplier(policy, SupplierFacts(score=supplier.score))
    if result.ok:
        return True, None
    violation = result.violations[0]
    if violation.code == "supplier_score_unknown":
        return (
            False,
            f"Supplier score is unavailable. Policy requires a score of at least "
            f"{policy.min_supplier_score}.",
        )
    return (
        False,
        f"Supplier score {_display_score(supplier.score)} is below the policy minimum of "
        f"{policy.min_supplier_score}.",
    )


def _to_out(
    opportunity: Opportunity,
    supplier: Supplier,
    item: CanonicalItem | None,
    policy: NegotiationPolicy,
) -> OpportunityOut:
    item_name = item.name if item is not None else "unknown item"
    can_negotiate, negotiate_block_reason = _negotiation_eligibility(supplier, policy)
    if opportunity.status != OpportunityStatus.OPEN.value:
        can_negotiate = False
        negotiate_block_reason = f"Opportunity is {opportunity.status}; only an open one can."
    return OpportunityOut(
        id=opportunity.id,
        kind=OpportunityKind(opportunity.kind),
        status=OpportunityStatus(opportunity.status),
        confidence=OpportunityConfidence(opportunity.confidence),
        title=title_for(opportunity.kind, item_name, supplier.name),
        supplier=OpportunitySupplierOut(id=supplier.id, name=supplier.name),
        item=None if item is None else OpportunityItemOut(id=item.id, name=item.name),
        identified_savings=opportunity.identified_savings,
        currency=opportunity.currency,
        annual_volume=opportunity.annual_volume,
        can_negotiate=can_negotiate,
        negotiate_block_reason=negotiate_block_reason,
        dismiss_reason=opportunity.dismiss_reason,
        baseline_changed_at=opportunity.baseline_changed_at,
        last_scanned_at=opportunity.last_scanned_at,
        created_at=opportunity.created_at,
        updated_at=opportunity.updated_at,
    )


async def _row_or_404(
    session: AsyncSession, opportunity_id: UUID
) -> tuple[Opportunity, Supplier, CanonicalItem | None]:
    row = (
        await session.execute(
            select(Opportunity, Supplier, CanonicalItem)
            .join(Supplier, Supplier.id == Opportunity.supplier_id)
            .outerjoin(CanonicalItem, CanonicalItem.id == Opportunity.canonical_item_id)
            .where(Opportunity.id == opportunity_id)
        )
    ).one_or_none()
    if row is None:
        raise NotFound(f"Opportunity {opportunity_id} was not found")
    return cast("tuple[Opportunity, Supplier, CanonicalItem | None]", tuple(row))


@router.get("", response_model=OpportunityPage)
async def list_opportunities(  # noqa: PLR0913, PLR0917 -- list filters plus pagination
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    status: OpportunityStatus | None = None,
    kind: OpportunityKind | None = None,
    confidence: OpportunityConfidence | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
) -> OpportunityPage:
    """List opportunities, savings desc, unverified rows last."""

    filters = []
    if status is not None:
        filters.append(Opportunity.status == status.value)
    if kind is not None:
        filters.append(Opportunity.kind == kind.value)
    if confidence is not None:
        filters.append(Opportunity.confidence == confidence.value)

    total = int(
        await session.scalar(select(func.count()).select_from(Opportunity).where(*filters)) or 0
    )
    unverified_last = case(
        (Opportunity.confidence == OpportunityConfidence.UNVERIFIED.value, 1), else_=0
    )
    rows = (
        await session.execute(
            select(Opportunity, Supplier, CanonicalItem)
            .join(Supplier, Supplier.id == Opportunity.supplier_id)
            .outerjoin(CanonicalItem, CanonicalItem.id == Opportunity.canonical_item_id)
            .where(*filters)
            .order_by(
                unverified_last,
                Opportunity.identified_savings.desc().nulls_last(),
                Opportunity.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    ).all()
    policy = await get_or_create_policy(session, principal.tenant_id)
    return OpportunityPage(
        items=[
            _to_out(opportunity, supplier, item, policy) for opportunity, supplier, item in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{opportunity_id}", response_model=OpportunityDetailOut)
async def get_opportunity(
    opportunity_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> OpportunityDetailOut:
    """Return one opportunity with its full ordered evidence chain."""

    opportunity, supplier, item = await _row_or_404(session, opportunity_id)
    chain = await build_chain(session, EvidenceSubjectType.OPPORTUNITY, opportunity.id)
    policy = await get_or_create_policy(session, principal.tenant_id)
    base = _to_out(opportunity, supplier, item, policy)
    return OpportunityDetailOut(
        **base.model_dump(),
        baseline_observation_id=opportunity.baseline_observation_id,
        alternative_type=opportunity.alternative_type,
        alternative_id=opportunity.alternative_id,
        evidence_chain=[EvidenceItemOut.from_item(one) for one in chain],
    )


@router.post("/{opportunity_id}/dismiss", response_model=OpportunityOut)
async def dismiss_opportunity(
    opportunity_id: UUID,
    payload: OpportunityDismiss,
    principal: Annotated[Principal, Depends(require(Permission.OPPORTUNITY_DISMISS))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> OpportunityOut:
    """Dismiss an opportunity with a reason. Status changes only, never deletes."""

    opportunity, supplier, item = await _row_or_404(session, opportunity_id)
    if opportunity.status != OpportunityStatus.OPEN.value:
        raise Conflict(
            f"only an open opportunity can be dismissed; this one is {opportunity.status}",
            type="opportunity_not_open",
        )
    before = snapshot(opportunity)
    opportunity.status = OpportunityStatus.DISMISSED.value
    opportunity.dismiss_reason = payload.reason
    await session.flush()
    await session.refresh(opportunity)
    await audit(
        session,
        action="opportunity.dismiss",
        entity_type="opportunity",
        entity_id=opportunity.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(opportunity)),
        actor=principal,
    )
    policy = await get_or_create_policy(session, principal.tenant_id)
    return _to_out(opportunity, supplier, item, policy)


__all__ = ["router"]
