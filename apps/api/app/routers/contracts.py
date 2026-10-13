"""Tenant-scoped contract and structured constraint endpoints."""

from datetime import UTC, datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.principal import Principal, current_principal
from app.db.tenant import tenant_session
from app.errors import Conflict, NotFound, ValidationFailed
from app.models.contract import Contract, ContractConstraint
from app.models.evidence import Evidence, EvidenceLink, EvidenceSourceType, EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.opportunity import Opportunity
from app.models.review import ReviewItem
from app.rules.contract_dates import expiry_state
from app.schemas.contract import (
    ConstraintValue,
    ContractConstraintOut,
    ContractConstraintUseOut,
    ContractCreate,
    ContractOut,
    ContractPage,
)
from app.services.audit import audit, snapshot
from app.services.contracts import add_constraint

router = APIRouter(prefix="/contracts", tags=["contracts"])


async def _contract_names(
    session: AsyncSession, contracts: list[Contract]
) -> tuple[dict[UUID, str], dict[UUID, str]]:
    """Supplier names and source document filenames for a batch of contracts (#621)."""

    from app.models.document import Document  # noqa: PLC0415 -- avoids model import cycles
    from app.models.supplier import Supplier  # noqa: PLC0415 -- avoids model import cycles

    supplier_ids = {contract.supplier_id for contract in contracts}
    document_ids = {contract.document_id for contract in contracts if contract.document_id}
    suppliers: dict[UUID, str] = {}
    filenames: dict[UUID, str] = {}
    if supplier_ids:
        rows = await session.execute(
            select(Supplier.id, Supplier.name).where(Supplier.id.in_(supplier_ids))
        )
        suppliers = {row.id: row.name for row in rows}
    if document_ids:
        rows = await session.execute(
            select(Document.id, Document.filename).where(Document.id.in_(document_ids))
        )
        filenames = {row.id: row.filename for row in rows if row.filename}
    return suppliers, filenames


def _contract_label(contract: Contract, supplier_name: str | None, filename: str | None) -> str:
    """What a person calls this contract: reference, file name, or supplier and date."""

    if contract.reference:
        return contract.reference
    if filename:
        return filename
    who = supplier_name or "unknown supplier"
    return f"Contract with {who}, effective {contract.effective_at.isoformat()}"


async def _contracts_out(session: AsyncSession, contracts: list[Contract]) -> list[ContractOut]:
    """Build the contract read model with clause consumers and review links."""

    today = datetime.now(UTC).date()
    supplier_names, filenames = await _contract_names(session, contracts)
    outputs = [
        ContractOut(
            id=contract.id,
            tenant_id=contract.tenant_id,
            supplier_id=contract.supplier_id,
            supplier_name=supplier_names.get(contract.supplier_id),
            document_id=contract.document_id,
            reference=contract.reference,
            label=_contract_label(
                contract,
                supplier_names.get(contract.supplier_id),
                None if contract.document_id is None else filenames.get(contract.document_id),
            ),
            effective_at=contract.effective_at,
            expires_at=contract.expires_at,
            constraints=[
                ContractConstraintOut.model_validate(constraint)
                for constraint in contract.constraints
            ],
            created_at=contract.created_at,
            updated_at=contract.updated_at,
            days_to_expiry=(
                None if contract.expires_at is None else (contract.expires_at - today).days
            ),
            renewal_notice_missed=state.notice_missed,
            renewal_notice_due=state.notice_due,
            expiring_soon=state.expiring_soon,
            expiry_status=state.status,
            renewed_until=state.renewed_until,
        )
        for contract in contracts
        for state in (expiry_state(contract.expires_at, contract.constraints, today),)
    ]
    constraints = [constraint for contract in contracts for constraint in contract.constraints]
    if not constraints:
        return outputs

    constraint_ids = [constraint.id for constraint in constraints]
    tenant_id = contracts[0].tenant_id
    uses: dict[UUID, list[ContractConstraintUseOut]] = {
        constraint_id: [] for constraint_id in constraint_ids
    }
    review_ids: dict[UUID, UUID] = {}

    for constraint in constraints:
        rule_name = _contract_rule_name(constraint)
        if rule_name is not None:
            uses[constraint.id].append(ContractConstraintUseOut(type="rule", label=rule_name))

    opportunity_rows = await session.execute(
        select(Evidence.source_id, Opportunity.id, CanonicalItem.name)
        .select_from(Evidence)
        .join(EvidenceLink, EvidenceLink.evidence_id == Evidence.id)
        .join(Opportunity, Opportunity.id == EvidenceLink.subject_id)
        .outerjoin(CanonicalItem, CanonicalItem.id == Opportunity.canonical_item_id)
        .where(
            Evidence.tenant_id == tenant_id,
            Evidence.source_type == EvidenceSourceType.CONTRACT_CONSTRAINT.value,
            Evidence.source_id.in_(constraint_ids),
            EvidenceLink.tenant_id == tenant_id,
            EvidenceLink.subject_type == EvidenceSubjectType.OPPORTUNITY.value,
            Opportunity.tenant_id == tenant_id,
        )
    )
    for constraint_id, opportunity_id, item_name in opportunity_rows:
        uses[constraint_id].append(
            ContractConstraintUseOut(
                type="opportunity",
                id=opportunity_id,
                # Named by its item, as the opportunities screen titles it (#798).
                label=item_name or "unknown item",
            )
        )

    review_rows = await session.execute(
        select(ReviewItem.subject_id, ReviewItem.id).where(
            ReviewItem.tenant_id == tenant_id,
            ReviewItem.subject_type == "contract_constraint",
            ReviewItem.subject_id.in_(constraint_ids),
        )
    )
    review_ids.update({subject_id: review_id for subject_id, review_id in review_rows})

    result: list[ContractOut] = []
    for contract, output in zip(contracts, outputs, strict=True):
        enriched_constraints = [
            output_constraint.model_copy(
                update={
                    "review_item_id": (
                        review_ids.get(constraint.id) if constraint.needs_review else None
                    ),
                    "used_by": sorted(uses[constraint.id], key=lambda use: (use.type, use.label)),
                }
            )
            for constraint, output_constraint in zip(
                contract.constraints, output.constraints, strict=True
            )
        ]
        result.append(output.model_copy(update={"constraints": enriched_constraints}))
    return result


def _contract_rule_name(constraint: ContractConstraint) -> str | None:
    """Name only the deterministic rules that consume a present clause value."""

    if constraint.needs_review:
        return None
    value = constraint.value
    rule_names = {
        "price_adjustment": "Contract breach detector",
        "renewal": "Contract renewal alert",
        "payment_terms": "Terms opportunity detector",
        "confidentiality": "Supplier confidentiality filter",
        "dates": "Contract expiry alert",
    }
    has_rule_data = (
        (constraint.kind == "price_adjustment" and value.get("cap_pct") is not None)
        or (
            constraint.kind == "renewal"
            and value.get("auto") is True
            and value.get("notice_days") is not None
        )
        or (
            constraint.kind == "payment_terms"
            and value.get("discount_pct") is not None
            and value.get("discount_days") is not None
        )
        or (constraint.kind == "confidentiality" and value.get("pricing_confidential") is True)
        or (constraint.kind == "dates" and value.get("expires_at") is not None)
    )
    return rule_names.get(constraint.kind) if has_rule_data else None


async def _contract_or_404(session: AsyncSession, contract_id: UUID) -> Contract:
    contract = await session.scalar(
        select(Contract)
        .options(selectinload(Contract.constraints))
        .where(Contract.id == contract_id)
    )
    if contract is None:
        raise NotFound(f"Contract {contract_id} was not found")
    return contract


def _contract_conflict(existing: Contract) -> Conflict:
    return Conflict(
        f"Contract already exists with id {existing.id}",
        type="contract_exists",
        title="Contract already exists",
    )


async def _insert_contract(session: AsyncSession, contract: Contract) -> None:
    if contract.reference is not None:
        existing = await session.scalar(
            select(Contract).where(
                Contract.supplier_id == contract.supplier_id,
                Contract.reference == contract.reference,
            )
        )
        if existing is not None:
            raise _contract_conflict(existing)
    try:
        async with session.begin_nested():
            session.add(contract)
            await session.flush()
    except IntegrityError as exc:
        if contract.reference is not None:
            existing = await session.scalar(
                select(Contract).where(
                    Contract.supplier_id == contract.supplier_id,
                    Contract.reference == contract.reference,
                )
            )
            if existing is not None:
                raise _contract_conflict(existing) from exc
        raise ValidationFailed(
            "expires_at must be later than effective_at",
            title="Invalid contract dates",
        ) from exc


@router.get("", response_model=ContractPage)
async def list_contracts(
    session: Annotated[AsyncSession, Depends(tenant_session)],
    supplier_id: UUID | None = None,
    active: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=9_223_372_036_854_775_807)] = 0,
) -> ContractPage:
    """List contracts, optionally restricted to active date ranges or one supplier."""

    filters = []
    if supplier_id is not None:
        filters.append(Contract.supplier_id == supplier_id)
    if active is True:
        today = datetime.now(UTC).date()
        filters.extend(
            (
                Contract.effective_at <= today,
                or_(Contract.expires_at.is_(None), Contract.expires_at >= today),
            )
        )
    total = int(
        await session.scalar(select(func.count()).select_from(Contract).where(*filters)) or 0
    )
    contracts = (
        await session.scalars(
            select(Contract)
            .options(selectinload(Contract.constraints))
            .where(*filters)
            .order_by(Contract.effective_at.desc(), Contract.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return ContractPage(
        items=await _contracts_out(session, list(contracts)),
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ContractOut, status_code=201)
async def create_contract(
    payload: ContractCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ContractOut:
    """Create a contract and any inline structured constraints."""

    from app.models.supplier import Supplier  # noqa: PLC0415 -- avoids model import cycles

    if await session.scalar(select(Supplier.id).where(Supplier.id == payload.supplier_id)) is None:
        raise NotFound(f"Supplier {payload.supplier_id} was not found")

    contract = Contract.new(
        tenant_id=principal.tenant_id,
        supplier_id=payload.supplier_id,
        document_id=payload.document_id,
        reference=payload.reference,
        effective_at=payload.effective_at,
        expires_at=payload.expires_at,
    )
    await _insert_contract(session, contract)
    await session.refresh(contract)
    await audit(
        session,
        action="contract.create",
        entity_type="contract",
        entity_id=contract.id,
        after=cast("dict[str, object]", snapshot(contract)),
        actor=principal,
    )
    for constraint in payload.constraints:
        await add_constraint(session, principal, contract.id, constraint)
    await session.flush()
    created = await _contract_or_404(session, contract.id)
    return (await _contracts_out(session, [created]))[0]


@router.get("/{contract_id}", response_model=ContractOut)
async def get_contract(
    contract_id: UUID,
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ContractOut:
    """Return a contract and all tenant-visible constraints."""

    contract = await _contract_or_404(session, contract_id)
    return (await _contracts_out(session, [contract]))[0]


@router.post("/{contract_id}/constraints", response_model=ContractConstraintOut, status_code=201)
async def create_constraint(
    contract_id: UUID,
    payload: ConstraintValue,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> ContractConstraint:
    """Add a typed clause constraint to a contract."""

    return await add_constraint(session, principal, contract_id, payload)


@router.delete("/{contract_id}/constraints/{constraint_id}", status_code=204)
async def delete_constraint(
    contract_id: UUID,
    constraint_id: UUID,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Response:
    """Delete a constraint without changing supplier confidentiality state."""

    constraint = await session.scalar(
        select(ContractConstraint).where(
            ContractConstraint.id == constraint_id,
            ContractConstraint.contract_id == contract_id,
        )
    )
    if constraint is None:
        raise NotFound(f"Contract constraint {constraint_id} was not found")
    before = snapshot(constraint)
    await session.delete(constraint)
    await session.flush()
    await audit(
        session,
        action="contract_constraint.delete",
        entity_type="contract_constraint",
        entity_id=constraint_id,
        before=cast("dict[str, object]", before),
        actor=principal,
    )
    await session.flush()
    return Response(status_code=204)


__all__ = ["router"]
