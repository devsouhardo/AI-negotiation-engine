"""Persist checked contract clauses, evidence, and review work."""

import re
from collections.abc import Mapping
from decimal import Decimal
from typing import cast
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.extract_contract import ContractExtraction, DatesConstraint, ExtractedConstraint
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.document import Document, DocumentStatus, set_status_and_audit
from app.models.evidence import EvidenceSourceType
from app.models.review import ReviewKind
from app.models.supplier import Supplier
from app.rules.contract_checks import validate_extraction
from app.schemas.contract import ConstraintValue
from app.services.audit import audit, snapshot
from app.services.evidence import create as create_evidence
from app.services.review import route_to_review

_CONFIDENCE_THRESHOLD = Decimal("0.8")
_NO_EXPIRY = re.compile(
    r"\b(?:no (?:fixed )?expiry|no expiration|perpetual|continues until terminated|"
    r"continues until termination|until terminated)\b",
    re.IGNORECASE,
)
_CONSTRAINT_SCHEMA: TypeAdapter[ConstraintValue] = TypeAdapter(ConstraintValue)


async def _review_document(
    session: AsyncSession,
    document: Document,
    *,
    reason: str,
) -> None:
    await set_status_and_audit(session, document, DocumentStatus.REVIEW, reason=reason)
    await route_to_review(
        session,
        kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
        subject_type="document",
        subject_id=document.id,
        reason=reason,
    )


def _stored_constraint_value(  # noqa: PLR0911 -- each kind maps to a distinct stored shape
    constraint: ExtractedConstraint,
) -> dict[str, object]:
    raw = constraint.value.model_dump(mode="python")
    if constraint.kind == "dates":
        return cast("dict[str, object]", constraint.value.model_dump(mode="json"))
    if constraint.kind == "pricing":
        pricing_type = cast("str", raw["type"])
        return {"basis": "fixed_list" if pricing_type == "fixed" else pricing_type}
    if constraint.kind == "min_volume":
        return cast("dict[str, object]", constraint.value.model_dump(mode="json"))
    if constraint.kind == "payment_terms":
        discount_pct = raw.get("discount_pct")
        return {
            "net_days": raw["net_days"],
            "discount_pct": (
                None if discount_pct is None else str(cast("Decimal", discount_pct) / Decimal(100))
            ),
            "discount_days": raw.get("discount_days"),
        }
    if constraint.kind == "renewal":
        return cast("dict[str, object]", constraint.value.model_dump(mode="json"))
    if constraint.kind == "termination":
        return cast("dict[str, object]", constraint.value.model_dump(mode="json"))
    if constraint.kind == "exclusivity":
        return {"exclusive": raw["exclusive"]}
    if constraint.kind == "price_adjustment":
        cap_pct = raw.get("cap_pct")
        return {
            "index": raw.get("index"),
            "cap_pct": None if cap_pct is None else str(cast("Decimal", cap_pct) / Decimal(100)),
        }
    if constraint.kind == "confidentiality":
        return {"pricing_confidential": raw["restricts_price_disclosure"]}
    raise ValueError(f"cannot persist contract constraint kind {constraint.kind!r}")


def _constraint_ref(constraint: ExtractedConstraint) -> str | None:
    if constraint.kind == "confidentiality":
        raw_ref = constraint.value.model_dump(mode="python").get("clause_ref")
        return raw_ref if isinstance(raw_ref, str) else None
    return None


async def _raise_do_not_cite(session: AsyncSession, supplier_id: UUID) -> None:
    supplier = await session.scalar(
        select(Supplier).where(Supplier.id == supplier_id).with_for_update()
    )
    if supplier is None or supplier.do_not_cite:
        return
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
    )


async def _persist_constraint(
    session: AsyncSession,
    document: Document,
    contract: Contract,
    extracted: ExtractedConstraint,
) -> ContractConstraint:
    kind = ConstraintKind(extracted.kind)
    review = extracted.confidence < _CONFIDENCE_THRESHOLD
    payload = _CONSTRAINT_SCHEMA.validate_python(
        {
            "kind": kind,
            "value": _stored_constraint_value(extracted),
            "clause_text": extracted.clause_text,
            "clause_ref": _constraint_ref(extracted),
            "page": extracted.page,
            "extraction_confidence": extracted.confidence,
        }
    )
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
        needs_review=review,
    )
    session.add(constraint)
    await session.flush()
    await audit(
        session,
        action="contract_constraint.create",
        entity_type="contract_constraint",
        entity_id=constraint.id,
        after=cast("dict[str, object]", snapshot(constraint)),
    )
    await create_evidence(
        session,
        source_type=EvidenceSourceType.CONTRACT_CONSTRAINT,
        source_id=constraint.id,
        quoted_text=extracted.clause_text,
        page=extracted.page,
        span={"start": extracted.char_start, "end": extracted.char_end},
        document_id=document.id,
    )
    if extracted.kind == "confidentiality" and value.get("pricing_confidential") is True:
        await _raise_do_not_cite(session, contract.supplier_id)
    if review:
        await route_to_review(
            session,
            kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
            subject_type="contract_constraint",
            subject_id=constraint.id,
            reason=(
                f"constraint confidence {extracted.confidence} is below {_CONFIDENCE_THRESHOLD}"
            ),
            dedupe_key=f"contract_constraint:{constraint.id}:low_confidence",
        )
    return constraint


async def persist_extraction(  # noqa: PLR0911 -- early exits prevent partial or guessed persistence
    session: AsyncSession,
    document: Document,
    extraction: ContractExtraction,
    page_texts: Mapping[int, str],
) -> Contract | None:
    """Check the spans and persist a contract and its constraint evidence.

    Missing clauses remain absent. A document without a verified supplier,
    explicit effective date, or known expiry status goes to human review
    without materializing guessed contract terms.
    """

    try:
        validate_extraction(extraction, page_texts)
    except ValueError as error:
        await _review_document(session, document, reason=f"contract_validation_failed:{error}")
        return None

    if document.supplier_id is None:
        await _review_document(session, document, reason="contract_supplier_missing")
        return None

    existing = await session.scalar(
        select(Contract)
        .where(Contract.document_id == document.id)
        .order_by(Contract.created_at.desc())
        .limit(1)
    )
    if existing is not None:
        return existing

    date_constraints = [item for item in extraction.constraints if item.kind == "dates"]
    if not date_constraints or any(
        not isinstance(item, DatesConstraint) for item in date_constraints
    ):
        await _review_document(session, document, reason="contract_dates_missing_or_ambiguous")
        return None
    effective_dates = {
        item.value.effective_at
        for item in date_constraints
        if isinstance(item, DatesConstraint) and item.value.effective_at is not None
    }
    expiration_dates = {
        item.value.expires_at
        for item in date_constraints
        if isinstance(item, DatesConstraint) and item.value.expires_at is not None
    }
    if len(effective_dates) != 1:
        await _review_document(
            session, document, reason="contract_effective_date_missing_or_ambiguous"
        )
        return None
    if len(expiration_dates) > 1:
        await _review_document(session, document, reason="contract_expiry_ambiguous")
        return None
    effective_at = next(iter(effective_dates))
    expires_at = next(iter(expiration_dates)) if expiration_dates else None
    explicitly_indefinite = any(
        _NO_EXPIRY.search(item.clause_text) is not None for item in date_constraints
    )
    if expires_at is None and not explicitly_indefinite:
        await _review_document(session, document, reason="contract_expiry_unknown")
        return None

    contract = Contract.new(
        tenant_id=document.tenant_id,
        supplier_id=document.supplier_id,
        document_id=document.id,
        effective_at=effective_at,
        expires_at=expires_at,
    )
    session.add(contract)
    await session.flush()
    await audit(
        session,
        action="contract.create",
        entity_type="contract",
        entity_id=contract.id,
        after=cast("dict[str, object]", snapshot(contract)),
    )
    for constraint in extraction.constraints:
        await _persist_constraint(session, document, contract, constraint)
    await session.flush()
    return contract


__all__ = ["persist_extraction"]
