"""Evidence creation, linking, chain-building and read-endpoint API tests."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.base import uuid7
from app.db.tenant import with_tenant
from app.errors import NotFound, ValidationFailed
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.document import Document, DocumentChunk, DocumentKind, DocumentStatus
from app.models.evidence import EvidenceLink, EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.quote import QuoteLine, SupplierQuote
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.services import evidence as evidence_service
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories import TenantIds


async def _tenant(db: AsyncSession, label: str, tenant_id: UUID) -> Tenant:
    tenant = Tenant(
        id=tenant_id,
        name=f"Evidence {label}",
        slug=f"evidence-{label}",
        auth_org_id=f"org-evidence-{label}",
        ingest_key=f"evidence-key-{label}",
    )
    db.add(tenant)
    await db.flush()
    return tenant


async def _canonical_item(
    db: AsyncSession, tenant_id: UUID, *, name: str = "Nitrile gloves"
) -> CanonicalItem:
    item = CanonicalItem.new(tenant_id=tenant_id, name=name, base_unit="each", category="safety")
    db.add(item)
    await db.flush()
    return item


async def _supplier(db: AsyncSession, tenant_id: UUID, *, name: str = "Apex Packaging") -> Supplier:
    supplier = Supplier.new(tenant_id=tenant_id, name=name, normalized_name=name.lower())
    db.add(supplier)
    await db.flush()
    return supplier


async def _price_observation(
    db: AsyncSession,
    tenant_id: UUID,
    *,
    canonical_item_id: UUID,
    supplier_id: UUID,
    normalized_unit_price: Decimal | None = None,
    **overrides: object,
) -> PriceObservation:
    defaults: dict[str, object] = {
        "tenant_id": tenant_id,
        "canonical_item_id": canonical_item_id,
        "supplier_id": supplier_id,
        "source_type": SourceType.INVOICE,
        "source_id": uuid4(),
        "observed_at": datetime(2026, 7, 14, tzinfo=UTC),
        "quoted_price": Decimal("48.00"),
        "quoted_unit": "box of 100",
        "currency": "USD",
        "tax_included": False,
        "incoterm": "DAP",
    }
    defaults.update(overrides)
    observation = PriceObservation.new(**defaults)  # type: ignore[arg-type]
    db.add(observation)
    await db.flush()
    if normalized_unit_price is not None:
        observation.normalized_unit_price = normalized_unit_price
        observation.normalization_status = NormalizationStatus.NORMALIZED.value
        await db.flush()
    return observation


async def _quote_line(
    db: AsyncSession, tenant_id: UUID, *, supplier_id: UUID, **overrides: object
) -> QuoteLine:
    quote = SupplierQuote.new(
        tenant_id=tenant_id, supplier_id=supplier_id, quoted_at=date(2026, 7, 20), currency="USD"
    )
    db.add(quote)
    await db.flush()
    defaults: dict[str, object] = {
        "tenant_id": tenant_id,
        "supplier_quote_id": quote.id,
        "line_no": 1,
        "supplier_description": "Nitrile gloves, case of 1000",
        "quoted_price": Decimal("0.55"),
        "quoted_unit": "each",
        "currency": "USD",
        "tax_included": True,
        "tax_rate": Decimal("0.2000"),
        "freight_amount": Decimal("30.00"),
        "incoterm": "EXW",
    }
    defaults.update(overrides)
    line = QuoteLine.new(**defaults)  # type: ignore[arg-type]
    db.add(line)
    await db.flush()
    return line


async def _contract_constraint(
    db: AsyncSession, tenant_id: UUID, *, supplier_id: UUID, **overrides: object
) -> tuple[ContractConstraint, Contract]:
    contract = Contract.new(
        tenant_id=tenant_id, supplier_id=supplier_id, effective_at=date(2026, 1, 1)
    )
    db.add(contract)
    await db.flush()
    defaults: dict[str, object] = {
        "tenant_id": tenant_id,
        "contract_id": contract.id,
        "kind": ConstraintKind.PRICING,
        "value": {"max_increase_pct": "5"},
        "clause_text": "Price shall not increase more than 5% annually.",
    }
    defaults.update(overrides)
    constraint = ContractConstraint.new(**defaults)  # type: ignore[arg-type]
    db.add(constraint)
    await db.flush()
    return constraint, contract


async def _document(db: AsyncSession, tenant_id: UUID, **overrides: object) -> Document:
    defaults: dict[str, object] = {
        "tenant_id": tenant_id,
        "storage_key": f"docs/{uuid4()}.pdf",
        "sha256": uuid4().hex,
        "kind": DocumentKind.OTHER.value,
        "status": DocumentStatus.EXTRACTED.value,
    }
    defaults.update(overrides)
    document = Document.new(**defaults)  # type: ignore[arg-type]
    db.add(document)
    await db.flush()
    return document


async def _document_chunk(
    db: AsyncSession, tenant_id: UUID, *, document_id: UUID, **overrides: object
) -> DocumentChunk:
    defaults: dict[str, object] = {
        "id": uuid7(),
        "tenant_id": tenant_id,
        "document_id": document_id,
        "page": 1,
        "ordinal": 0,
        "char_start": 0,
        "char_end": 40,
        "text": "supporting notes",
    }
    defaults.update(overrides)
    chunk = DocumentChunk(**defaults)
    db.add(chunk)
    await db.flush()
    return chunk


@pytest.mark.gate
@pytest.mark.asyncio
async def test_create_from_price_observation_and_link_to_subject(db: AsyncSession) -> None:
    tenant = await _tenant(db, "create-link", TenantIds.first)
    await db.commit()
    async with with_tenant(db, tenant.id):
        item = await _canonical_item(db, tenant.id)
        supplier = await _supplier(db, tenant.id)
        observation = await _price_observation(
            db,
            tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            normalized_unit_price=Decimal("0.520"),
        )

        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=observation.id,
            quoted_text="48.00 / box 100",
        )
        subject_id = uuid4()
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.SAVINGS_EVENT,
            subject_id=subject_id,
            evidence_id=evidence.id,
            role=EvidenceRole.BASELINE,
        )

        chain = await evidence_service.build_chain(
            db, EvidenceSubjectType.SAVINGS_EVENT, subject_id
        )

    assert len(chain) == 1
    assert chain[0].source_summary["normalized_unit_price"] == Decimal("0.520")
    assert chain[0].source_summary["supplier_id"] == supplier.id
    assert chain[0].source_summary["currency"] == "USD"


@pytest.mark.asyncio
async def test_create_unknown_source_404(db: AsyncSession) -> None:
    tenant = await _tenant(db, "unknown-source", TenantIds.first)
    await db.commit()
    async with with_tenant(db, tenant.id):
        with pytest.raises(NotFound) as excinfo:
            await evidence_service.create(
                db,
                source_type=EvidenceSourceType.PRICE_OBSERVATION,
                source_id=uuid4(),
                quoted_text="x",
            )

    assert excinfo.value.status == 404
    assert excinfo.value.type == "evidence_source_not_found"


@pytest.mark.asyncio
async def test_create_empty_quoted_text_422(db: AsyncSession) -> None:
    tenant = await _tenant(db, "empty-quote", TenantIds.first)
    await db.commit()
    async with with_tenant(db, tenant.id):
        item = await _canonical_item(db, tenant.id)
        supplier = await _supplier(db, tenant.id)
        observation = await _price_observation(
            db, tenant.id, canonical_item_id=item.id, supplier_id=supplier.id
        )

        with pytest.raises(ValidationFailed) as excinfo:
            await evidence_service.create(
                db,
                source_type=EvidenceSourceType.PRICE_OBSERVATION,
                source_id=observation.id,
                quoted_text="   ",
            )

    assert excinfo.value.status == 422
    assert excinfo.value.type == "validation_error"


@pytest.mark.asyncio
async def test_create_document_mismatch_422(db: AsyncSession) -> None:
    tenant = await _tenant(db, "doc-mismatch", TenantIds.first)
    await db.commit()
    async with with_tenant(db, tenant.id):
        supplier = await _supplier(db, tenant.id)
        matching_document = await _document(db, tenant.id)
        other_document = await _document(db, tenant.id)
        quote_line = await _quote_line(
            db, tenant.id, supplier_id=supplier.id, evidence_document_id=matching_document.id
        )

        with pytest.raises(ValidationFailed) as excinfo:
            await evidence_service.create(
                db,
                source_type=EvidenceSourceType.QUOTE_LINE,
                source_id=quote_line.id,
                quoted_text="0.55 each",
                document_id=other_document.id,
            )

    assert excinfo.value.status == 422
    assert excinfo.value.type == "document_mismatch"


@pytest.mark.asyncio
async def test_link_is_idempotent(db: AsyncSession) -> None:
    tenant = await _tenant(db, "idempotent-link", TenantIds.first)
    await db.commit()
    async with with_tenant(db, tenant.id):
        item = await _canonical_item(db, tenant.id)
        supplier = await _supplier(db, tenant.id)
        observation = await _price_observation(
            db, tenant.id, canonical_item_id=item.id, supplier_id=supplier.id
        )
        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=observation.id,
            quoted_text="48.00 / box 100",
        )
        subject_id = uuid4()

        first = await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.SAVINGS_EVENT,
            subject_id=subject_id,
            evidence_id=evidence.id,
            role=EvidenceRole.BASELINE,
        )
        second = await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.SAVINGS_EVENT,
            subject_id=subject_id,
            evidence_id=evidence.id,
            role=EvidenceRole.BASELINE,
        )

        count = await db.scalar(
            select(func.count())
            .select_from(EvidenceLink)
            .where(EvidenceLink.evidence_id == evidence.id)
        )

    assert first.id == second.id
    assert count == 1


@pytest.mark.gate
@pytest.mark.asyncio
async def test_gloves_chain_has_five_items_in_order(db: AsyncSession) -> None:
    """Baseline PO-5521, quote SQ-2031-B, two freight/VAT assumptions, calc; no contract."""

    tenant = await _tenant(db, "gloves", TenantIds.first)
    await db.commit()
    async with with_tenant(db, tenant.id):
        item = await _canonical_item(db, tenant.id)
        apex = await _supplier(db, tenant.id, name="Apex Packaging")
        meridian = await _supplier(db, tenant.id, name="Meridian Foods")

        baseline_observation = await _price_observation(
            db,
            tenant.id,
            canonical_item_id=item.id,
            supplier_id=apex.id,
            normalized_unit_price=Decimal("0.480000"),
        )
        quote_line = await _quote_line(db, tenant.id, supplier_id=meridian.id)
        notes_document = await _document(db, tenant.id)
        vat_chunk = await _document_chunk(
            db,
            tenant.id,
            document_id=notes_document.id,
            ordinal=0,
            text="20% VAT excluded from the landed unit price",
        )
        freight_chunk = await _document_chunk(
            db,
            tenant.id,
            document_id=notes_document.id,
            ordinal=1,
            text="freight 30.00 allocated over 1,000 units",
        )
        calc_chunk = await _document_chunk(
            db,
            tenant.id,
            document_id=notes_document.id,
            ordinal=2,
            text="(0.520 - 0.488) x 120,000 = 3,840.00 USD/yr",
        )

        baseline_evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=baseline_observation.id,
            quoted_text="48.00 / box 100",
        )
        quote_evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.QUOTE_LINE,
            source_id=quote_line.id,
            quoted_text="0.55 each inc 20% VAT, EXW, freight 30.00 per order",
        )
        vat_evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.DOCUMENT_CHUNK,
            source_id=vat_chunk.id,
            quoted_text=vat_chunk.text,
        )
        freight_evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.DOCUMENT_CHUNK,
            source_id=freight_chunk.id,
            quoted_text=freight_chunk.text,
        )
        calc_evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.DOCUMENT_CHUNK,
            source_id=calc_chunk.id,
            quoted_text=calc_chunk.text,
        )

        subject_id = uuid4()
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.SAVINGS_EVENT,
            subject_id=subject_id,
            evidence_id=baseline_evidence.id,
            role=EvidenceRole.BASELINE,
        )
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.SAVINGS_EVENT,
            subject_id=subject_id,
            evidence_id=quote_evidence.id,
            role=EvidenceRole.QUOTE,
        )
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.SAVINGS_EVENT,
            subject_id=subject_id,
            evidence_id=vat_evidence.id,
            role=EvidenceRole.ASSUMPTION,
            ordinal=0,
        )
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.SAVINGS_EVENT,
            subject_id=subject_id,
            evidence_id=freight_evidence.id,
            role=EvidenceRole.ASSUMPTION,
            ordinal=1,
        )
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.SAVINGS_EVENT,
            subject_id=subject_id,
            evidence_id=calc_evidence.id,
            role=EvidenceRole.CALC,
        )

        chain = await evidence_service.build_chain(
            db, EvidenceSubjectType.SAVINGS_EVENT, subject_id
        )

    assert len(chain) == 5
    assert [entry.role for entry in chain] == [
        EvidenceRole.BASELINE,
        EvidenceRole.QUOTE,
        EvidenceRole.ASSUMPTION,
        EvidenceRole.ASSUMPTION,
        EvidenceRole.CALC,
    ]
    assert not any(entry.role == EvidenceRole.CONTRACT for entry in chain)
    assert chain[2].quoted_text == vat_chunk.text
    assert chain[3].quoted_text == freight_chunk.text
    assert chain[4].quoted_text == calc_chunk.text


@pytest.mark.asyncio
async def test_get_evidence_by_id_200(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant = await _tenant(db, "get-200", TenantIds.first)
    await db.commit()
    async with with_tenant(db, tenant.id):
        item = await _canonical_item(db, tenant.id)
        supplier = await _supplier(db, tenant.id)
        observation = await _price_observation(
            db, tenant.id, canonical_item_id=item.id, supplier_id=supplier.id
        )
        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=observation.id,
            quoted_text="48.00 / box 100",
        )

    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    response = await client.get(f"/evidence/{evidence.id}", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(evidence.id)
    assert body["source_type"] == "price_observation"


@pytest.mark.asyncio
async def test_get_evidence_other_tenant_404(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    tenant_a = await _tenant(db, "other-tenant-a", uuid4())
    tenant_b = await _tenant(db, "other-tenant-b", uuid4())
    await db.commit()
    async with with_tenant(db, tenant_a.id):
        item = await _canonical_item(db, tenant_a.id)
        supplier = await _supplier(db, tenant_a.id)
        observation = await _price_observation(
            db, tenant_a.id, canonical_item_id=item.id, supplier_id=supplier.id
        )
        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=observation.id,
            quoted_text="48.00 / box 100",
        )

    # Otherwise session.get() below would return the identity-mapped Python
    # object created above without a real round trip, masking whatever RLS
    # would have done for a genuinely separate request.
    db.expunge_all()

    headers_b = auth_headers(tenant_b.id, "buyer", org_id=tenant_b.auth_org_id)
    response = await client.get(f"/evidence/{evidence.id}", headers=headers_b)

    assert response.status_code == 404
    assert response.json()["type"] == "not_found"


@pytest.mark.asyncio
async def test_delete_source_with_evidence_fails(db: AsyncSession) -> None:
    """A contract_constraint with evidence attached cannot be deleted (on delete restrict).

    evidence.source_id is a polymorphic reference with no single foreign key
    across the five source tables, so the guarantee is enforced by a
    database trigger (evidence_source_delete_guard, installed in the evidence
    migration on every source table) rather than by an ordinary FK. The
    trigger raises a Postgres exception whose message identifies it as
    "evidence_attached" -- the same semantic a 409 conflict response carries
    at the API layer.
    """

    tenant = await _tenant(db, "delete-guard", TenantIds.first)
    await db.commit()

    with pytest.raises(DBAPIError, match="evidence_attached"):
        async with with_tenant(db, tenant.id):
            supplier = await _supplier(db, tenant.id)
            constraint, _contract = await _contract_constraint(
                db, tenant.id, supplier_id=supplier.id
            )
            await evidence_service.create(
                db,
                source_type=EvidenceSourceType.CONTRACT_CONSTRAINT,
                source_id=constraint.id,
                quoted_text=constraint.clause_text,
            )
            await db.execute(
                text("DELETE FROM contract_constraint WHERE id = :id"), {"id": constraint.id}
            )
    await db.rollback()


COVERS = [
    "GET /evidence/{evidence_id}",
]
