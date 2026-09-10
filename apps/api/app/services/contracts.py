"""Contract persistence and confidentiality side effects."""

from typing import cast
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.principal import Principal
from app.errors import NotFound
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.supplier import Supplier
from app.schemas.contract import ConstraintValue
from app.services.audit import audit, snapshot


async def add_constraint(
    session: AsyncSession,
    principal: Principal,
    contract_id: UUID,
    payload: ConstraintValue,
) -> ContractConstraint:
    """Persist one constraint and raise a supplier confidentiality flag when required."""

    contract = await session.scalar(
        select(Contract)
        .options(selectinload(Contract.constraints))
        .where(Contract.id == contract_id)
    )
    if contract is None:
        raise NotFound(f"Contract {contract_id} was not found")

    value = cast("dict[str, object]", payload.value.model_dump(mode="json"))
    constraint = ContractConstraint.new(
        tenant_id=contract.tenant_id,
        contract_id=contract.id,
        kind=payload.kind,
        value=value,
        clause_text=payload.clause_text,
        clause_ref=payload.clause_ref,
        page=payload.page,
        extraction_confidence=payload.extraction_confidence,
    )

    if payload.kind == ConstraintKind.CONFIDENTIALITY and value["pricing_confidential"] is True:
        supplier = await session.scalar(
            select(Supplier).where(Supplier.id == contract.supplier_id).with_for_update()
        )
        if supplier is None:
            raise NotFound(f"Supplier {contract.supplier_id} was not found")
        before = snapshot(supplier)
        await session.execute(
            update(Supplier).where(Supplier.id == supplier.id).values(do_not_cite=True)
        )
        await session.refresh(supplier)
        await audit(
            session,
            action="supplier.do_not_cite",
            entity_type="supplier",
            entity_id=supplier.id,
            before=cast("dict[str, object]", before),
            after=cast("dict[str, object]", snapshot(supplier)),
            actor=principal,
        )

    session.add(constraint)
    contract.constraints.append(constraint)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise
    await audit(
        session,
        action="contract_constraint.create",
        entity_type="contract_constraint",
        entity_id=constraint.id,
        after=cast("dict[str, object]", snapshot(constraint)),
        actor=principal,
    )
    return constraint


__all__ = ["add_constraint"]
