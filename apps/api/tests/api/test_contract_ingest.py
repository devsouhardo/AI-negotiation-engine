"""Contract extraction persistence, review routing, and evidence integration."""

from collections.abc import Sequence
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.ai.extract_contract import ContractExtraction, _IncomingExtraction
from app.db.base import uuid7
from app.db.tenant import with_tenant
from app.jobs.extract_contract import extract_contract_job
from app.models.audit import AuditLog
from app.models.contract import ConstraintKind, ContractConstraint
from app.models.document import Document, DocumentChunk, DocumentKind, DocumentStatus
from app.models.evidence import Evidence, EvidenceSourceType
from app.models.review import ReviewItem, ReviewKind
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.services.contract_ingest import persist_extraction
from app.services.opportunities import _price_cap
from pytest import MonkeyPatch
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _document(db: AsyncSession) -> tuple[Tenant, Supplier, Document]:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Contract ingest {suffix}",
        auth_org_id=f"contract-ingest-{suffix}",
        slug=f"contract-ingest-{suffix}",
    )
    tenant.id = uuid7()
    supplier = Supplier.new(
        tenant_id=tenant.id,
        name=f"Apex {suffix}",
        normalized_name=f"apex-{suffix}",
        do_not_cite=False,
    )
    document = Document.new(
        tenant_id=tenant.id,
        storage_key=f"tenants/{tenant.id}/contract.pdf",
        filename="contract.pdf",
        mime="application/pdf",
        sha256=uuid4().hex,
        supplier_id=supplier.id,
        kind=DocumentKind.CONTRACT.value,
        status=DocumentStatus.CLASSIFIED.value,
        meta={"page_count": 1},
    )
    async with with_tenant(db, tenant.id):
        db.add(tenant)
        await db.flush()
        db.add(supplier)
        await db.flush()
        db.add(document)
        await db.flush()
    return tenant, supplier, document


def _build_extraction(
    constraints: Sequence[dict[str, object]],
) -> tuple[ContractExtraction, dict[int, str]]:
    clauses = [str(item["clause_text"]) for item in constraints]
    page_text = "\n".join(clauses)
    cursor = 0
    raw: list[dict[str, object]] = []
    for item, clause in zip(constraints, clauses, strict=True):
        start = page_text.index(clause, cursor)
        end = start + len(clause)
        cursor = end
        raw.append(
            {
                "kind": item["kind"],
                "value": item["value"],
                "clause_text": clause,
                "page": 1,
                "char_start": start,
                "char_end": end,
                "confidence": item.get("confidence", "0.99"),
            }
        )
    return ContractExtraction.model_validate({"constraints": raw}), {1: page_text}


def _apex_extraction() -> tuple[ContractExtraction, dict[int, str]]:
    return _build_extraction(
        [
            {
                "kind": "dates",
                "value": {"effective_at": "2025-10-01", "expires_at": None},
                "clause_text": "Effective Date: 2025-10-01.",
            },
            {
                "kind": "dates",
                "value": {"effective_at": None, "expires_at": "2026-09-30"},
                "clause_text": "This Agreement expires 2026-09-30.",
            },
            {
                "kind": "pricing",
                "value": {"type": "fixed", "notes": "fixed list"},
                "clause_text": "Supplier will provide products from its fixed list.",
            },
            {
                "kind": "min_volume",
                "value": {"amount": "300000", "currency": "USD", "period": "year"},
                "clause_text": "Buyer commits to a minimum annual purchase volume of USD 300,000.",
            },
            {
                "kind": "payment_terms",
                "value": {"net_days": 45, "discount_pct": None, "discount_days": None},
                "clause_text": "Invoices are payable Net 45.",
            },
            {
                "kind": "renewal",
                "value": {"auto": True, "term_months": 12, "notice_days": 60},
                "clause_text": (
                    "This Agreement automatically renews for 12 months unless either party gives "
                    "60 days written notice."
                ),
            },
            {
                "kind": "termination",
                "value": {"notice_days": 90, "for_convenience": True},
                "clause_text": (
                    "Either party may terminate this Agreement for convenience with 90 days "
                    "written notice."
                ),
            },
            {
                "kind": "exclusivity",
                "value": {"exclusive": False, "scope": None},
                "clause_text": "This Agreement is non-exclusive.",
            },
            {
                "kind": "price_adjustment",
                "value": {"cap_pct": "3", "index": "CPI", "frequency": "annual"},
                "clause_text": "Annual price adjustments are capped at 3 percent and tied to CPI.",
            },
            {
                "kind": "confidentiality",
                "value": {"restricts_price_disclosure": True, "clause_ref": None},
                "clause_text": (
                    "Supplier pricing information is confidential and may not be disclosed to "
                    "third parties."
                ),
            },
        ]
    )


@pytest.mark.asyncio
async def test_apex_msa_yields_cap_3_terms_45_renewal_confidentiality(
    db: AsyncSession,
) -> None:
    tenant, supplier, document = await _document(db)
    extraction, pages = _apex_extraction()

    async with with_tenant(db, tenant.id):
        contract = await persist_extraction(db, document, extraction, pages)
        assert contract is not None
        constraints = list(
            (
                await db.scalars(
                    select(ContractConstraint).where(ContractConstraint.contract_id == contract.id)
                )
            ).all()
        )
        persisted_supplier = await db.get(Supplier, supplier.id)

    by_kind = {constraint.kind: constraint for constraint in constraints}
    assert contract.effective_at.isoformat() == "2025-10-01"
    assert contract.expires_at is not None and contract.expires_at.isoformat() == "2026-09-30"
    assert {
        (constraint.value["effective_at"], constraint.value["expires_at"])
        for constraint in constraints
        if constraint.kind == ConstraintKind.DATES.value
    } == {("2025-10-01", None), (None, "2026-09-30")}
    assert Decimal(str(by_kind[ConstraintKind.PRICE_ADJUSTMENT.value].value["cap_pct"])) == Decimal(
        "0.03"
    )
    assert by_kind[ConstraintKind.PAYMENT_TERMS.value].value["net_days"] == 45
    assert by_kind[ConstraintKind.RENEWAL.value].value == {
        "auto": True,
        "term_months": 12,
        "notice_days": 60,
    }
    assert by_kind[ConstraintKind.CONFIDENTIALITY.value].value["pricing_confidential"] is True
    assert persisted_supplier is not None and persisted_supplier.do_not_cite is True


@pytest.mark.asyncio
async def test_confidentiality_sets_do_not_cite_and_audits(db: AsyncSession) -> None:
    tenant, supplier, document = await _document(db)
    extraction, pages = _build_extraction(
        [
            {
                "kind": "dates",
                "value": {"effective_at": "2025-10-01", "expires_at": None},
                "clause_text": (
                    "Effective Date: 2025-10-01. The agreement is perpetual and continues until "
                    "terminated."
                ),
            },
            {
                "kind": "confidentiality",
                "value": {"restricts_price_disclosure": True, "clause_ref": "8.4"},
                "clause_text": (
                    "Section 8.4: Supplier pricing is confidential and shall not be disclosed."
                ),
            },
        ]
    )

    async with with_tenant(db, tenant.id):
        contract = await persist_extraction(db, document, extraction, pages)
        assert contract is not None
        audits = list(
            (
                await db.scalars(
                    select(AuditLog).where(
                        AuditLog.entity_id == supplier.id,
                        AuditLog.action == "supplier.do_not_cite",
                    )
                )
            ).all()
        )
        persisted_supplier = await db.get(Supplier, supplier.id)

    assert persisted_supplier is not None and persisted_supplier.do_not_cite is True
    assert len(audits) == 1
    assert audits[0].before is not None and audits[0].before["do_not_cite"] is False
    assert audits[0].after is not None and audits[0].after["do_not_cite"] is True
    assert contract.supplier_id == supplier.id


@pytest.mark.asyncio
async def test_low_confidence_constraint_flagged_and_ignored_by_detectors(
    db: AsyncSession,
) -> None:
    tenant, supplier, document = await _document(db)
    extraction, pages = _build_extraction(
        [
            {
                "kind": "dates",
                "value": {"effective_at": "2025-10-01", "expires_at": None},
                "clause_text": (
                    "Effective Date: 2025-10-01. The agreement is perpetual and continues until "
                    "terminated."
                ),
            },
            {
                "kind": "price_adjustment",
                "value": {"cap_pct": "3", "index": "CPI", "frequency": "annual"},
                "clause_text": "Annual adjustments are capped at 3 percent and tied to CPI.",
                "confidence": "0.65",
            },
        ]
    )

    async with with_tenant(db, tenant.id):
        contract = await persist_extraction(db, document, extraction, pages)
        assert contract is not None
        constraint = await db.scalar(
            select(ContractConstraint).where(
                ContractConstraint.contract_id == contract.id,
                ContractConstraint.kind == ConstraintKind.PRICE_ADJUSTMENT.value,
            )
        )
        assert constraint is not None
        review = await db.scalar(
            select(ReviewItem).where(
                ReviewItem.subject_type == "contract_constraint",
                ReviewItem.subject_id == constraint.id,
                ReviewItem.kind == ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
            )
        )

        date_document = Document.new(
            tenant_id=tenant.id,
            storage_key=f"tenants/{tenant.id}/low-confidence-dates.pdf",
            filename="low-confidence-dates.pdf",
            mime="application/pdf",
            sha256=uuid4().hex,
            supplier_id=supplier.id,
            kind=DocumentKind.CONTRACT.value,
            status=DocumentStatus.CLASSIFIED.value,
            meta={"page_count": 1},
        )
        db.add(date_document)
        await db.flush()
        date_extraction, date_pages = _build_extraction(
            [
                {
                    "kind": "dates",
                    "value": {"effective_at": "2026-10-01", "expires_at": None},
                    "clause_text": (
                        "Effective Date: 2026-10-01. The agreement is perpetual and continues "
                        "until terminated."
                    ),
                    "confidence": "0.65",
                },
                {
                    "kind": "price_adjustment",
                    "value": {"cap_pct": "5", "index": "CPI", "frequency": "annual"},
                    "clause_text": "Annual adjustments are capped at 5 percent and tied to CPI.",
                },
            ]
        )
        date_contract = await persist_extraction(db, date_document, date_extraction, date_pages)
        assert date_contract is not None
        date_constraint = await db.scalar(
            select(ContractConstraint).where(
                ContractConstraint.contract_id == date_contract.id,
                ContractConstraint.kind == ConstraintKind.DATES.value,
            )
        )
        assert date_constraint is not None
        date_review = await db.scalar(
            select(ReviewItem).where(
                ReviewItem.subject_type == "contract_constraint",
                ReviewItem.subject_id == date_constraint.id,
                ReviewItem.kind == ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
            )
        )
        cap = await _price_cap(db, tenant.id, supplier.id)

    assert constraint is not None and constraint.needs_review is True
    assert review is not None and review.status == "open"
    assert date_constraint is not None and date_constraint.needs_review is True
    assert date_review is not None and date_review.status == "open"
    assert cap is None


@pytest.mark.asyncio
async def test_evidence_rows_created_per_constraint(db: AsyncSession) -> None:
    tenant, _, document = await _document(db)
    extraction, pages = _build_extraction(
        [
            {
                "kind": "dates",
                "value": {"effective_at": "2025-10-01", "expires_at": None},
                "clause_text": (
                    "Effective Date: 2025-10-01. The agreement is perpetual and continues until "
                    "terminated."
                ),
            },
            {
                "kind": "payment_terms",
                "value": {"net_days": 45, "discount_pct": None, "discount_days": None},
                "clause_text": "Invoices are payable Net 45.",
            },
            {
                "kind": "price_adjustment",
                "value": {"cap_pct": "3", "index": "CPI", "frequency": "annual"},
                "clause_text": "Annual adjustments are capped at 3 percent and tied to CPI.",
            },
        ]
    )

    async with with_tenant(db, tenant.id):
        contract = await persist_extraction(db, document, extraction, pages)
        assert contract is not None
        constraints = list(
            (
                await db.scalars(
                    select(ContractConstraint).where(ContractConstraint.contract_id == contract.id)
                )
            ).all()
        )
        evidence = list(
            (
                await db.scalars(
                    select(Evidence).where(
                        Evidence.source_type == EvidenceSourceType.CONTRACT_CONSTRAINT.value,
                        Evidence.source_id.in_([constraint.id for constraint in constraints]),
                    )
                )
            ).all()
        )

    assert len(evidence) == len(constraints) == 3
    assert {item.source_id for item in evidence} == {item.id for item in constraints}
    assert all(item.document_id == document.id and item.page == 1 for item in evidence)
    assert all(
        item.span is not None and "start" in item.span and "end" in item.span for item in evidence
    )


COVERS: list[str] = []


class _CountingProvider:
    def __init__(self, constraints: list[dict[str, object]]) -> None:
        self._constraints = constraints
        self.calls = 0

    async def complete_structured(self, **kwargs: object) -> object:
        del kwargs
        self.calls += 1
        value = _IncomingExtraction.model_validate({"constraints": self._constraints})
        return SimpleNamespace(value=value)


@pytest.mark.asyncio
async def test_failed_contract_check_routes_to_review_without_retry(
    db: AsyncSession, monkeypatch: MonkeyPatch
) -> None:
    tenant, _supplier, document = await _document(db)
    exclusivity = "Exclusivity. None. Buyer may source the same items from other suppliers."
    page_text = f"Effective Date: 2025-10-01.\n{exclusivity}"
    provider = _CountingProvider(
        [
            {
                "kind": "exclusivity",
                "value": {"exclusive": False, "scope": None},
                "clause_text": exclusivity,
                "page": 1,
                "confidence": "0.95",
            }
        ]
    )
    monkeypatch.setattr("app.jobs.extract_contract._provider", lambda session: provider)

    async with with_tenant(db, tenant.id):
        db.add(
            DocumentChunk(
                tenant_id=tenant.id,
                document_id=document.id,
                page=1,
                ordinal=0,
                char_start=0,
                char_end=len(page_text),
                text=page_text,
            )
        )
        await db.flush()
        await extract_contract_job(db, {"document_id": str(document.id)})
        reviews = list(
            (await db.scalars(select(ReviewItem).where(ReviewItem.subject_id == document.id))).all()
        )

    assert provider.calls == 1
    assert document.status == DocumentStatus.REVIEW.value
    assert str(document.meta["status_reason"]).startswith("contract_validation_failed:")
    assert any(item.reason.startswith("contract_validation_failed:") for item in reviews)


__all__: list[str] = []
