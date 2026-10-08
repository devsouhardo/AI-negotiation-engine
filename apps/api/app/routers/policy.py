"""Negotiation policy endpoints: any member reads, only an admin writes."""

import dataclasses
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_role
from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationState
from app.models.negotiation_policy import NegotiationPolicy
from app.models.supplier import Supplier
from app.rules import policy as policy_rules
from app.rules.autonomy import options as autonomy_options
from app.schemas.base import DisplayPrice
from app.schemas.policy import AutonomyOptionRead, NegotiationPolicyRead, NegotiationPolicyUpdate
from app.services import autonomy, platform_flags
from app.services.policy import base_currency, get_or_create_policy, update_policy

router = APIRouter(tags=["policy"])


async def _read(session: AsyncSession, policy: NegotiationPolicy) -> NegotiationPolicyRead:
    """The policy row plus the autonomy ladder as the policy screen shows it."""

    gates = await platform_flags.gates_passed(session)
    read = NegotiationPolicyRead.model_validate(policy)
    read.autonomy_level = await autonomy.current_level(session, policy.tenant_id)
    read.base_currency = await base_currency(session, policy.tenant_id)
    read.autonomy_options = [
        AutonomyOptionRead(
            level=option.level,
            label=option.label,
            enabled=option.enabled,
            reason=option.reason,
        )
        for option in autonomy_options(gates_passed=gates)
    ]
    return read


@router.get("/policy", response_model=NegotiationPolicyRead)
async def get_policy(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> NegotiationPolicyRead:
    """Return the current tenant's negotiation policy, creating defaults on first read."""

    return await _read(session, await get_or_create_policy(session, principal.tenant_id))


@router.put("/policy", response_model=NegotiationPolicyRead)
async def put_policy(
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    patch: NegotiationPolicyUpdate,
) -> NegotiationPolicyRead:
    """Apply an admin policy patch and return the resulting row."""

    return await _read(session, await update_policy(session, principal.tenant_id, patch, principal))


class ViolationOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    detail: str
    limit: Decimal | int | None
    actual: Decimal | int | None


class DraftImpactOut(BaseModel):
    """One open ask re-evaluated against unsaved limits (#263's DraftImpact)."""

    model_config = ConfigDict(extra="forbid")

    negotiation_id: UUID
    supplier_name: str
    item_name: str
    state: str
    target_price: Decimal
    reference_price: DisplayPrice | None
    concession_pct: Decimal | None
    ok: bool
    violations: list[ViolationOut]


_OPEN_ASK_STATES = (
    NegotiationState.TARGET_SET.value,
    NegotiationState.ASK_DRAFTED.value,
    NegotiationState.WAITING_APPROVAL.value,
)


@dataclasses.dataclass(slots=True)
class _Limits:
    """The stored policy with the caller's unsaved values laid over it. Not
    frozen: ``PolicyLimits`` declares plain attributes, which mypy will not
    accept from read-only dataclass fields."""

    max_concession_pct: Decimal
    min_supplier_score: int
    spend_high_threshold: Decimal
    payment_terms_max_days: int
    allow_volume_commitments: bool
    allow_contract_changes: bool


def _overlay(policy: NegotiationPolicy, patch: NegotiationPolicyUpdate) -> _Limits:
    return _Limits(
        max_concession_pct=(
            policy.max_concession_pct
            if patch.max_concession_pct is None
            else patch.max_concession_pct
        ),
        min_supplier_score=(
            policy.min_supplier_score
            if patch.min_supplier_score is None
            else patch.min_supplier_score
        ),
        spend_high_threshold=(
            policy.spend_high_threshold
            if patch.spend_high_threshold is None
            else patch.spend_high_threshold
        ),
        payment_terms_max_days=(
            policy.payment_terms_max_days
            if patch.payment_terms_max_days is None
            else patch.payment_terms_max_days
        ),
        allow_volume_commitments=(
            policy.allow_volume_commitments
            if patch.allow_volume_commitments is None
            else patch.allow_volume_commitments
        ),
        allow_contract_changes=(
            policy.allow_contract_changes
            if patch.allow_contract_changes is None
            else patch.allow_contract_changes
        ),
    )


@router.post("/policy/dry-run", response_model=list[DraftImpactOut])
async def dry_run_policy(
    patch: NegotiationPolicyUpdate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> list[DraftImpactOut]:
    """Evaluate unsaved limits against every open ask; stores nothing.

    The policy screen calls this with the form's current values so the
    admin sees which drafts would fail before saving. The same rules the
    target and firewall paths apply run here, on the persisted prices only.
    """

    limits = _overlay(await get_or_create_policy(session, principal.tenant_id), patch)
    rows = (
        await session.execute(
            select(Negotiation, Supplier, CanonicalItem)
            .join(Supplier, Supplier.id == Negotiation.supplier_id)
            .join(CanonicalItem, CanonicalItem.id == Negotiation.canonical_item_id)
            .where(
                Negotiation.tenant_id == principal.tenant_id,
                Negotiation.state.in_(_OPEN_ASK_STATES),
                Negotiation.target_price.is_not(None),
            )
            .order_by(Negotiation.updated_at.desc())
        )
    ).all()
    result: list[DraftImpactOut] = []
    for negotiation, supplier, item in rows:
        target = negotiation.target_price
        if target is None:
            continue
        verdict = policy_rules.evaluate(
            policy_rules.ProposedAsk(
                target_price=target,
                reference_price=negotiation.reference_price,
                payment_terms_days=0,
            ),
            limits,
            policy_rules.SupplierFacts(
                score=int(supplier.score) if supplier.score is not None else None,
                strategic=False,
                spend_12m={},
            ),
            policy_rules.PolicyContext(walk_away_price=negotiation.walk_away_price),
        )
        reference = negotiation.reference_price
        result.append(
            DraftImpactOut(
                negotiation_id=negotiation.id,
                supplier_name=supplier.name,
                item_name=item.name,
                state=negotiation.state,
                target_price=target,
                reference_price=reference,
                concession_pct=(
                    None
                    if reference is None or reference <= 0
                    else policy_rules.concession_pct(target, reference)
                ),
                ok=verdict.ok,
                violations=[
                    ViolationOut(**dataclasses.asdict(violation))
                    for violation in verdict.violations
                ],
            )
        )
    return result


__all__ = ["router"]
