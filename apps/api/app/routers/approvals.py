"""Approval queue endpoints: list, read, approve, reject."""

from datetime import date
from decimal import Decimal
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, current_principal
from app.db.guard import current_tenant_id
from app.db.tenant import tenant_session
from app.errors import NotFound
from app.models.approval import Approval, ApprovalStatus
from app.models.item import CanonicalItem
from app.models.negotiation import RiskTier
from app.models.supplier import Supplier
from app.models.tenant import AppUser
from app.rules.display import price
from app.schemas.approval import ApprovalApproveRequest, ApprovalOut, ApprovalRejectRequest
from app.services import approvals as approvals_service
from app.services.subject_link import subject_link

router = APIRouter(prefix="/approvals", tags=["approvals"])


async def _subject_summary(session: AsyncSession, approval: Approval) -> str | None:
    if approval.subject_type != "negotiation_message":
        return None
    terms = approval.subject_snapshot
    if not terms:
        # A row written without a snapshot; every requested approval has one (#633).
        return None
    supplier = await session.get(Supplier, UUID(cast("str", terms["supplier_id"])))
    item = await session.get(CanonicalItem, UUID(cast("str", terms["canonical_item_id"])))
    target = terms.get("target_price")
    ask = f"{price(Decimal(str(target)))} {terms['currency']}" if target is not None else "no ask"
    supplier_name = supplier.name if supplier is not None else "unknown supplier"
    item_name = item.name if item is not None else "unknown item"
    if approvals_service.action_of(approval) == approvals_service.ACCEPT_COUNTER:
        return f"Accept {supplier_name}'s counter, {item_name}, {ask}"
    return f"{supplier_name}, {item_name}, {ask}"


async def _user_name(session: AsyncSession, user_id: UUID | None) -> str | None:
    """A person's display name for an app_user id: name, then email (#621)."""
    if user_id is None:
        return None
    user = await session.get(AppUser, user_id)
    if user is None:
        return "Unknown user"
    return user.name or str(user.email)


async def serialize_approval(
    session: AsyncSession, approval: Approval, actor: Principal
) -> ApprovalOut:
    reasons = cast("list[str]", approval.risk_assessment.get("reasons", []))
    agreed_from = approval.subject_snapshot.get("agreed_from")
    return ApprovalOut(
        id=approval.id,
        tenant_id=approval.tenant_id,
        subject_type=approval.subject_type,
        subject_id=approval.subject_id,
        risk_tier=RiskTier(approval.risk_tier),
        status=ApprovalStatus(approval.status),
        requested_by=approval.requested_by,
        requested_by_name=await _user_name(session, approval.requested_by) or "Unknown user",
        decided_by=approval.decided_by,
        decided_by_name=await _user_name(session, approval.decided_by),
        decided_at=approval.decided_at,
        reason=approval.reason,
        policy_result=approval.policy_result,
        why_this_tier=reasons,
        subject_summary=await _subject_summary(session, approval),
        subject_link=await subject_link(session, approval.subject_type, approval.subject_id),
        action=approvals_service.action_of(approval),
        agreed_from=(None if agreed_from is None else date.fromisoformat(str(agreed_from))),
        allowed_actions=approvals_service.allowed_actions(approval, actor),
        created_at=approval.created_at,
        updated_at=approval.updated_at,
    )


async def _approval_or_404(session: AsyncSession, approval_id: UUID) -> Approval:
    approval = await session.scalar(
        select(Approval).where(
            Approval.id == approval_id,
            Approval.tenant_id == current_tenant_id.get(),
        )
    )
    if approval is None:
        raise NotFound(f"Approval {approval_id} was not found")
    return approval


@router.get("", response_model=list[ApprovalOut])
async def list_approvals(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    status: ApprovalStatus | None = None,
) -> list[ApprovalOut]:
    """List approvals for the tenant, optionally filtered by status."""

    filters = [Approval.tenant_id == current_tenant_id.get()]
    if status is not None:
        filters.append(Approval.status == status.value)
    rows = (
        await session.scalars(
            select(Approval)
            .where(*filters)
            .order_by(Approval.created_at.desc(), Approval.id.desc())
        )
    ).all()
    return [await serialize_approval(session, approval, principal) for approval in rows]


@router.get("/{approval_id}", response_model=ApprovalOut)
async def get_approval(
    approval_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ApprovalOut:
    """Return one approval or a tenant-scoped 404."""

    approval = await _approval_or_404(session, approval_id)
    return await serialize_approval(session, approval, principal)


@router.post("/{approval_id}/approve", response_model=ApprovalOut)
async def approve_approval(
    approval_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    payload: ApprovalApproveRequest | None = None,
) -> ApprovalOut:
    """Approve a pending approval; role and self-decision rules live in the service."""

    approval = await _approval_or_404(session, approval_id)
    note = payload.note if payload is not None else None
    updated = await approvals_service.decide(session, approval, "approve", principal, note)
    return await serialize_approval(session, updated, principal)


@router.post("/{approval_id}/reject", response_model=ApprovalOut)
async def reject_approval(
    approval_id: UUID,
    payload: ApprovalRejectRequest,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ApprovalOut:
    """Reject a pending approval with a required reason."""

    approval = await _approval_or_404(session, approval_id)
    updated = await approvals_service.decide(session, approval, "reject", principal, payload.reason)
    return await serialize_approval(session, updated, principal)


__all__ = ["router"]
