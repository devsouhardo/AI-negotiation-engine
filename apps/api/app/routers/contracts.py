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
from app.schemas.contract import (
    ConstraintValue,
    ContractConstraintOut,
    ContractCreate,
    ContractOut,
    ContractPage,
)
from app.services.audit import audit, snapshot
from app.services.contracts import add_constraint

router = APIRouter(prefix="/contracts", tags=["contracts"])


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
        items=[ContractOut.model_validate(contract) for contract in contracts],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ContractOut, status_code=201)
async def create_contract(
    payload: ContractCreate,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Contract:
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
    return await _contract_or_404(session, contract.id)


@router.get("/{contract_id}", response_model=ContractOut)
async def get_contract(
    contract_id: UUID,
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> Contract:
    """Return a contract and all tenant-visible constraints."""

    return await _contract_or_404(session, contract_id)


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
