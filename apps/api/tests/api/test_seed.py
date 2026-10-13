"""The Harbor Fresh Foods seed is complete, repeatable, and safe to reset."""

from collections.abc import AsyncIterator, Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from app.config import Settings
from app.db.engine import _async_database_url
from app.db.tenant import with_tenant
from app.models.approval import Approval, ApprovalStatus
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.document import (
    Document,
    DocumentChunk,
    DocumentKind,
    DocumentSource,
    DocumentStatus,
)
from app.models.evidence import (
    Evidence,
    EvidenceLink,
    EvidenceRole,
    EvidenceSourceType,
    EvidenceSubjectType,
)
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.negotiation import (
    Negotiation,
    NegotiationMessage,
    NegotiationState,
    RiskTier,
)
from app.models.negotiation_policy import NegotiationPolicy
from app.models.price_observation import PriceObservation
from app.models.quote import QuoteLine, SupplierQuote
from app.models.savings import SavingsEvent, SavingsStage
from app.models.supplier import Supplier, SupplierContact
from app.models.supplier_score import supplier_score_history
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.rules.normalize import normalize
from app.rules.types import NormalizedPrice
from app.seed.harbor_fresh import DATASET, SeedRefused, _reset_seeded, _seed_id, seed_tenant
from app.services import evidence as evidence_service
from app.services import opportunities as opportunities_service
from app.services import savings_analytics
from app.services.negotiation_fsm import Event, transition
from app.services.normalization import _line_input, fx_for_session
from sqlalchemy import delete, insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool


@pytest.fixture
async def seeded_session(
    engine: AsyncEngine, settings: Settings
) -> AsyncIterator[tuple[AsyncSession, Tenant]]:
    """Use a unique committed tenant because the seed owns its transaction.

    ``seed_tenant`` commits for real (that is the point of an idempotent seed
    tool), so this fixture must delete everything it left behind. Without
    this, the committed rows outlive the test and are visible to every other
    test sharing the same database for the rest of the session.

    Seeding (like Alembic) is administrative tooling, never reachable from a
    request path, so it runs through the migrate role rather than the
    NOSUPERUSER runtime role ``engine`` binds to -- ``price_observation`` is
    permanent evidence with DELETE revoked from that runtime role
    (0191_role_grants_least_privilege), and both ``seed --reset`` and this
    fixture's own teardown need to remove seeded observations.
    """

    migrate_url = str(settings.DATABASE_URL_TEST_MIGRATE or settings.DATABASE_URL_TEST)
    migrate_engine = create_async_engine(_async_database_url(migrate_url), poolclass=NullPool)
    slug = f"seed-{uuid4().hex[:12]}"
    try:
        async with AsyncSession(migrate_engine, expire_on_commit=False) as session:
            result = await seed_tenant(slug, session=session)
            tenant = result.tenant
            try:
                yield session, tenant
            finally:
                async with with_tenant(session, tenant.id):
                    await _reset_seeded(session, tenant.id)
                    # A test may add its own out-of-band row (e.g. proving
                    # --reset leaves manual rows alone); sweep those too so
                    # the tenant itself can be deleted. TenantSettings is
                    # deliberately not deleted by _reset_seeded (it is not a
                    # seed-owned child row), so this fixture deletes it
                    # itself to leave a clean database.
                    await session.execute(
                        delete(SupplierContact).where(SupplierContact.tenant_id == tenant.id)
                    )
                    await session.execute(delete(Supplier).where(Supplier.tenant_id == tenant.id))
                    await session.execute(
                        delete(TenantSettings).where(TenantSettings.tenant_id == tenant.id)
                    )
                    await session.execute(
                        delete(NegotiationPolicy).where(NegotiationPolicy.tenant_id == tenant.id)
                    )
                await session.execute(delete(Tenant).where(Tenant.id == tenant.id))
                await session.commit()
    finally:
        await migrate_engine.dispose()


async def test_seed_twice_is_idempotent(seeded_session: tuple[AsyncSession, Tenant]) -> None:
    session, tenant = seeded_session
    before: dict[str, int] = {}
    async with with_tenant(session, tenant.id):
        for model in (Supplier, CanonicalItem, SupplierQuote, Contract, Negotiation, SavingsEvent):
            before[model.__tablename__] = len((await session.scalars(select(model))).all())

    result = await seed_tenant(tenant.slug, session=session)
    assert result.changed is False
    async with with_tenant(session, tenant.id):
        after = {
            model.__tablename__: len((await session.scalars(select(model))).all())
            for model in (
                Supplier,
                CanonicalItem,
                SupplierQuote,
                Contract,
                Negotiation,
                SavingsEvent,
            )
        }
    assert after == before


async def test_counts_match_dataset(seeded_session: tuple[AsyncSession, Tenant]) -> None:
    session, tenant = seeded_session
    async with with_tenant(session, tenant.id):
        assert (
            len(
                (
                    await session.scalars(select(Supplier).where(Supplier.tenant_id == tenant.id))
                ).all()
            )
            == 6
        )
        assert (
            len(
                (
                    await session.scalars(
                        select(CanonicalItem).where(CanonicalItem.tenant_id == tenant.id)
                    )
                ).all()
            )
            == 6
        )
        assert (
            len(
                (
                    await session.scalars(
                        select(SupplierQuote).where(SupplierQuote.tenant_id == tenant.id)
                    )
                ).all()
            )
            == 4
        )
        assert (
            len(
                (
                    await session.scalars(select(Contract).where(Contract.tenant_id == tenant.id))
                ).all()
            )
            == 3
        )
        assert (
            len(
                (
                    await session.scalars(
                        select(Negotiation).where(Negotiation.tenant_id == tenant.id)
                    )
                ).all()
            )
            == 2
        )
        pending_approvals = (
            await session.scalars(
                select(Approval).where(
                    Approval.tenant_id == tenant.id,
                    Approval.status == ApprovalStatus.PENDING.value,
                )
            )
        ).all()
        assert len(pending_approvals) == 1
        assert pending_approvals[0].risk_tier == RiskTier.MEDIUM.value
        realized = (
            await session.scalars(
                select(SavingsEvent).where(
                    SavingsEvent.tenant_id == tenant.id,
                    SavingsEvent.status == SavingsStage.REALIZED.value,
                )
            )
        ).all()
        assert len(realized) == 1


async def test_seed_savings_summary_matches_seeded_events(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    """The savings screen's default period (Q3 2026) reports exactly the seeded SE-77.

    The mock's quarter (48,200 / 31,400 / 12,900 / 6,150) is not reachable from the
    six seeded items, so the seed's summary is pinned to its own ledger rows (#553).
    """

    session, tenant = seeded_session
    spec = DATASET.savings
    async with with_tenant(session, tenant.id):
        summary = await savings_analytics.summary(
            session, period_from=date(2026, 7, 1), period_to=date(2026, 9, 30)
        )
    assert summary.identified == spec.identified_savings
    assert summary.identified_probable == Decimal(0)
    assert summary.asked == spec.identified_savings
    assert summary.agreed == spec.agreed_savings
    assert summary.realized == spec.realized_savings


async def test_seed_savings_event_evidence_names_its_sources(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    """#610: SE-77 cites its baseline invoice, the written acceptance and INV-8930."""

    session, tenant = seeded_session
    async with with_tenant(session, tenant.id):
        events = await savings_analytics.events(session, status=SavingsStage.REALIZED)
    refs = {ref.role.value: ref for ref in events[0].evidence}
    assert refs["baseline"].reference == "INV-8790"
    assert refs["acceptance"].reference == "Supplier email"
    assert refs["acceptance"].href == f"/negotiations/{events[0].negotiation_id}"
    assert refs["realization"].reference == "INV-8930"
    assert refs["realization"].date == date(2026, 9, 3)
    assert refs["realization"].href == f"/items/{events[0].item_id}"


async def test_apex_do_not_cite_and_confidentiality_constraint(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_session
    async with with_tenant(session, tenant.id):
        apex = await session.scalar(
            select(Supplier).where(
                Supplier.tenant_id == tenant.id,
                Supplier.name == "Apex Packaging Co",
            )
        )
        assert apex is not None
        assert apex.do_not_cite is True
        contract = await session.scalar(
            select(Contract).where(
                Contract.tenant_id == tenant.id,
                Contract.reference == "CON-11",
            )
        )
        assert contract is not None
        constraint = await session.scalar(
            select(ContractConstraint).where(
                ContractConstraint.contract_id == contract.id,
                ContractConstraint.tenant_id == tenant.id,
                ContractConstraint.kind == ConstraintKind.CONFIDENTIALITY.value,
            )
        )
        assert constraint is not None
        assert constraint.value == {"pricing_confidential": True}


async def test_crestline_case_pack_unconfirmed(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_session
    async with with_tenant(session, tenant.id):
        item = await session.scalar(
            select(CanonicalItem).where(
                CanonicalItem.tenant_id == tenant.id,
                CanonicalItem.name == "Nitrile gloves, medium",
            )
        )
        assert item is not None
        case = await session.scalar(
            select(ItemPack).where(
                ItemPack.canonical_item_id == item.id,
                ItemPack.tenant_id == tenant.id,
                ItemPack.pack_name == "case",
            )
        )
        assert case is not None
        assert case.units_per_pack == 1000
        assert case.confirmed is False


async def test_seeded_normalized_prices_match_normalizer(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    """Every seeded observation's stored price is what the normalizer produces (#624)."""

    session, tenant = seeded_session
    async with with_tenant(session, tenant.id):
        fx = await fx_for_session(session, DATASET.tenant.currency)
        observations = (
            await session.scalars(
                select(PriceObservation).where(PriceObservation.tenant_id == tenant.id)
            )
        ).all()
        assert observations
        mismatches = []
        for observation in observations:
            line, pack, _ = await _line_input(session, observation)
            result = normalize(line, pack, fx, DATASET.tenant.currency)
            assert isinstance(result, NormalizedPrice), (observation.quoted_price, result)
            if result.landed_unit_price != observation.normalized_unit_price:
                mismatches.append(
                    (
                        observation.quoted_price,
                        observation.quoted_unit,
                        observation.normalized_unit_price,
                        result.landed_unit_price,
                    )
                )
    assert mismatches == []


async def test_gloves_annual_volume_is_genuinely_source_linked(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    """ITM-1001's 120,000-unit annual basis comes from real invoice-linked rows.

    #467: `_annual_volume()` only counts `PriceObservation` rows whose
    `source_id` joins a real `InvoiceLine` (CLAUDE.md rule 6, provenance).
    The mock declares 120,000 units/yr for gloves; the seed must create
    genuine linked trailing rows that actually sum to that, not merely
    claim the number in `ItemSeed.volume`.
    """
    session, tenant = seeded_session
    async with with_tenant(session, tenant.id):
        item = await session.scalar(
            select(CanonicalItem).where(
                CanonicalItem.tenant_id == tenant.id,
                CanonicalItem.name == "Nitrile gloves, medium",
            )
        )
        assert item is not None
        volume = await opportunities_service._annual_volume(
            session, tenant.id, item.id, datetime.now(UTC)
        )
    assert volume == Decimal("120000")


async def test_reset_removes_only_seeded_rows(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_session
    async with with_tenant(session, tenant.id):
        manual = Supplier.new(
            tenant_id=tenant.id,
            name="Manual Supplier",
            normalized_name="manual supplier",
            do_not_cite=False,
        )
        session.add(manual)

    await seed_tenant(tenant.slug, session=session, reset=True)
    async with with_tenant(session, tenant.id):
        suppliers = (
            await session.scalars(select(Supplier).where(Supplier.tenant_id == tenant.id))
        ).all()
        assert {supplier.name for supplier in suppliers} == {
            "Manual Supplier",
            "Apex Packaging Co",
            "Meridian Supplies",
            "Crestline Distribution",
            "Nordic Labels AB",
            "Delta Gloves GmbH",
            "Bluepeak Logistics",
        }


async def test_reset_removes_run_rows_built_on_seeded_rows(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    """A run's savings event and score history point at seeded rows; reset still succeeds."""

    session, tenant = seeded_session
    observation_id = _seed_id(tenant.id, "observation:invoice:INV-8790")
    async with with_tenant(session, tenant.id):
        observation = await session.get(PriceObservation, observation_id)
        assert observation is not None
        assert observation.canonical_item_id is not None
        run_event = SavingsEvent.new(
            tenant_id=tenant.id,
            canonical_item_id=observation.canonical_item_id,
            supplier_id=observation.supplier_id,
            baseline_price=Decimal("4.85"),
            baseline_source="invoice",
            baseline_observation_id=observation_id,
            baseline_date=datetime.now(UTC).date(),
            quantity=Decimal(10),
            currency="USD",
        )
        session.add(run_event)
        await session.flush()
        run_event_id = run_event.id
        # The score job's history is a plain table with no mapped class.
        score_id = uuid4()
        await session.execute(
            insert(supplier_score_history).values(
                id=score_id,
                tenant_id=tenant.id,
                supplier_id=observation.supplier_id,
                scored_at=datetime.now(UTC),
                score=Decimal(80),
                components={},
            )
        )

    await seed_tenant(tenant.slug, session=session, reset=True)

    async with with_tenant(session, tenant.id):
        assert await session.get(SavingsEvent, run_event_id) is None
        assert await session.get(PriceObservation, observation_id) is not None
        history = select(supplier_score_history.c.id).where(supplier_score_history.c.id == score_id)
        assert await session.scalar(history) is None


async def test_reset_removes_seeded_evidence_but_preserves_non_seed_evidence(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_session
    async with with_tenant(session, tenant.id):
        quote = await session.scalar(
            select(SupplierQuote).where(
                SupplierQuote.tenant_id == tenant.id,
                SupplierQuote.reference == "SQ-2031-B",
            )
        )
        assert quote is not None
        quote_line = await session.scalar(
            select(QuoteLine).where(
                QuoteLine.tenant_id == tenant.id,
                QuoteLine.supplier_quote_id == quote.id,
            )
        )
        assert quote_line is not None
        observation = await session.scalar(
            select(PriceObservation).where(
                PriceObservation.tenant_id == tenant.id,
                PriceObservation.id == _seed_id(tenant.id, "observation:invoice:INV-8790"),
            )
        )
        assert observation is not None

        seed_quote_evidence = await evidence_service.create(
            session,
            source_type=EvidenceSourceType.QUOTE_LINE,
            source_id=quote_line.id,
            quoted_text="0.55 / each",
        )
        seed_observation_evidence = await evidence_service.create(
            session,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=observation.id,
            quoted_text="4.85 / roll",
        )
        subject_id = uuid4()
        await evidence_service.link(
            session,
            subject_type=EvidenceSubjectType.OPPORTUNITY,
            subject_id=subject_id,
            evidence_id=seed_quote_evidence.id,
            role=EvidenceRole.QUOTE,
        )
        await evidence_service.link(
            session,
            subject_type=EvidenceSubjectType.OPPORTUNITY,
            subject_id=subject_id,
            evidence_id=seed_observation_evidence.id,
            role=EvidenceRole.BASELINE,
        )

        seeded_document = await session.get(
            Document, _seed_id(tenant.id, "document:spoof:apex-pack-billing")
        )
        assert seeded_document is not None
        seeded_chunk = DocumentChunk(
            id=uuid4(),
            tenant_id=tenant.id,
            document_id=seeded_document.id,
            page=1,
            ordinal=0,
            char_start=0,
            char_end=11,
            text="seeded chunk",
        )
        session.add(seeded_chunk)
        await session.flush()
        seeded_chunk_evidence = await evidence_service.create(
            session,
            source_type=EvidenceSourceType.DOCUMENT_CHUNK,
            source_id=seeded_chunk.id,
            quoted_text=seeded_chunk.text,
        )
        await evidence_service.link(
            session,
            subject_type=EvidenceSubjectType.OPPORTUNITY,
            subject_id=subject_id,
            evidence_id=seeded_chunk_evidence.id,
            role=EvidenceRole.CONTRACT,
        )

        non_seed_document = Document.new(
            tenant.id,
            storage_key=f"tenants/{tenant.id}/documents/non-seed-evidence",
            filename="non-seed.txt",
            mime="text/plain",
            size=12,
            sha256=f"non-seed-{uuid4().hex}",
            source=DocumentSource.UPLOAD.value,
            kind=DocumentKind.OTHER.value,
            status=DocumentStatus.PARSED.value,
        )
        session.add(non_seed_document)
        await session.flush()
        non_seed_chunk = DocumentChunk(
            id=uuid4(),
            tenant_id=tenant.id,
            document_id=non_seed_document.id,
            page=1,
            ordinal=0,
            char_start=0,
            char_end=12,
            text="non-seed text",
        )
        session.add(non_seed_chunk)
        await session.flush()
        non_seed_evidence = await evidence_service.create(
            session,
            source_type=EvidenceSourceType.DOCUMENT_CHUNK,
            source_id=non_seed_chunk.id,
            quoted_text=non_seed_chunk.text,
        )
        await evidence_service.link(
            session,
            subject_type=EvidenceSubjectType.OPPORTUNITY,
            subject_id=subject_id,
            evidence_id=non_seed_evidence.id,
            role=EvidenceRole.CONTRACT,
        )

    before_seed_ids = {
        "quote_line": quote_line.id,
        "observation": observation.id,
    }
    reset_result = await seed_tenant(tenant.slug, session=session, reset=True)
    assert reset_result.changed is True

    async with with_tenant(session, tenant.id):
        assert await session.get(Evidence, seed_quote_evidence.id) is None
        assert await session.get(Evidence, seed_observation_evidence.id) is None
        assert await session.get(Evidence, seeded_chunk_evidence.id) is None
        assert (
            await session.scalar(
                select(EvidenceLink).where(
                    EvidenceLink.tenant_id == tenant.id,
                    EvidenceLink.evidence_id.in_(
                        [
                            seed_quote_evidence.id,
                            seed_observation_evidence.id,
                            seeded_chunk_evidence.id,
                        ]
                    ),
                )
            )
            is None
        )
        preserved = await session.get(Evidence, non_seed_evidence.id)
        assert preserved is not None
        assert (
            await session.scalar(
                select(EvidenceLink).where(
                    EvidenceLink.tenant_id == tenant.id,
                    EvidenceLink.evidence_id == non_seed_evidence.id,
                )
            )
            is not None
        )

        recreated_quote_line = await session.get(QuoteLine, before_seed_ids["quote_line"])
        recreated_observation = await session.get(PriceObservation, before_seed_ids["observation"])
        assert recreated_quote_line is not None
        assert recreated_observation is not None

    assert (await seed_tenant(tenant.slug, session=session)).changed is False

    async with with_tenant(session, tenant.id):
        await session.execute(
            delete(EvidenceLink).where(EvidenceLink.evidence_id == non_seed_evidence.id)
        )
        await session.execute(delete(Evidence).where(Evidence.id == non_seed_evidence.id))
        await session.execute(delete(DocumentChunk).where(DocumentChunk.id == non_seed_chunk.id))
        await session.execute(delete(Document).where(Document.id == non_seed_document.id))


async def test_catalog_items_have_stable_supplier_sku(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_session
    async with with_tenant(session, tenant.id):
        items = (
            await session.scalars(select(CatalogItem).where(CatalogItem.tenant_id == tenant.id))
        ).all()
        assert items
        skus = {item.id: item.supplier_sku for item in items}
    assert all(sku is not None for sku in skus.values())

    result = await seed_tenant(tenant.slug, session=session)
    assert result.changed is False

    async with with_tenant(session, tenant.id):
        items_again = (
            await session.scalars(select(CatalogItem).where(CatalogItem.tenant_id == tenant.id))
        ).all()
        assert {item.id: item.supplier_sku for item in items_again} == skus


async def test_policy_endpoint_returns_seeded_score_minimum(
    seeded_session: tuple[AsyncSession, Tenant],
    client: httpx.AsyncClient,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    session, tenant = seeded_session
    async with with_tenant(session, tenant.id):
        seeded = await session.scalar(
            select(NegotiationPolicy).where(NegotiationPolicy.tenant_id == tenant.id)
        )
    # The seed writes the row itself; GET /policy must not be what creates it.
    assert seeded is not None
    assert seeded.min_supplier_score == 60
    assert seeded.spend_high_threshold == Decimal("25000")

    response = await client.get(
        "/policy", headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(seeded.id)
    assert body["min_supplier_score"] == 60


async def test_reset_preserves_tenant_settings(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_session
    async with with_tenant(session, tenant.id):
        before = await session.scalar(
            select(TenantSettings).where(TenantSettings.tenant_id == tenant.id)
        )
        assert before is not None
        before_id = before.id
        seeded_retention = before.retention_days
        before.retention_days = seeded_retention + 1
        await session.flush()

    await seed_tenant(tenant.slug, session=session, reset=True)

    async with with_tenant(session, tenant.id):
        after = await session.scalar(
            select(TenantSettings).where(TenantSettings.tenant_id == tenant.id)
        )
        assert after is not None
        assert after.id == before_id
        assert after.retention_days == seeded_retention


async def test_seed_links_real_auth_org_id(settings: Settings) -> None:
    """A tenant seeded after the auth service's own organization exists gets that
    organization's real id as ``auth_org_id``, not the ``seed-{slug}`` placeholder.

    ``app.auth.principal``'s tenant lookup is ``Tenant.auth_org_id == claims.org_id``,
    and ``claims.org_id`` is always the auth service's real organization id
    (``apps/auth/src/claims.ts``): a placeholder can never match it, for any tenant.
    """

    migrate_url = str(settings.DATABASE_URL_TEST_MIGRATE or settings.DATABASE_URL_TEST)
    migrate_engine = create_async_engine(_async_database_url(migrate_url), poolclass=NullPool)
    slug = f"seed-{uuid4().hex[:12]}"
    real_org_id = uuid4()
    try:
        async with AsyncSession(migrate_engine, expire_on_commit=False) as session:
            # apron_test never runs the auth service's own migration; create just
            # enough of its schema to prove the real-id lookup, the same shape
            # Better Auth's migration gives the dev database.
            await session.execute(text("CREATE SCHEMA IF NOT EXISTS auth"))
            await session.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS auth.organization "
                    "(id uuid PRIMARY KEY, name text NOT NULL, slug text NOT NULL UNIQUE, "
                    '"createdAt" timestamptz NOT NULL)'
                )
            )
            await session.execute(
                text(
                    'INSERT INTO auth.organization (id, name, slug, "createdAt") '
                    "VALUES (:id, :name, :slug, now())"
                ),
                {"id": str(real_org_id), "name": "Test Org", "slug": slug},
            )
            await session.commit()
            result = await seed_tenant(slug, session=session)
            tenant = result.tenant
            try:
                assert tenant.auth_org_id == str(real_org_id)
            finally:
                async with with_tenant(session, tenant.id):
                    await _reset_seeded(session, tenant.id)
                    await session.execute(
                        delete(SupplierContact).where(SupplierContact.tenant_id == tenant.id)
                    )
                    await session.execute(delete(Supplier).where(Supplier.tenant_id == tenant.id))
                    await session.execute(
                        delete(TenantSettings).where(TenantSettings.tenant_id == tenant.id)
                    )
                    await session.execute(
                        delete(NegotiationPolicy).where(NegotiationPolicy.tenant_id == tenant.id)
                    )
                await session.execute(delete(Tenant).where(Tenant.id == tenant.id))
                await session.execute(
                    text("DELETE FROM auth.organization WHERE id = :id"), {"id": str(real_org_id)}
                )
                await session.commit()
    finally:
        await migrate_engine.dispose()


async def test_empty_seed_provisions_the_organization_tenant_without_data(
    settings: Settings,
) -> None:
    """``--empty`` provisions the second e2e tenant: named after its organization, no rows."""

    migrate_url = str(settings.DATABASE_URL_TEST_MIGRATE or settings.DATABASE_URL_TEST)
    migrate_engine = create_async_engine(_async_database_url(migrate_url), poolclass=NullPool)
    slug = f"empty-{uuid4().hex[:12]}"
    org_id = uuid4()
    try:
        async with AsyncSession(migrate_engine, expire_on_commit=False) as session:
            await session.execute(text("CREATE SCHEMA IF NOT EXISTS auth"))
            await session.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS auth.organization "
                    "(id uuid PRIMARY KEY, name text NOT NULL, slug text NOT NULL UNIQUE, "
                    '"createdAt" timestamptz NOT NULL)'
                )
            )
            await session.execute(
                text(
                    'INSERT INTO auth.organization (id, name, slug, "createdAt") '
                    "VALUES (:id, :name, :slug, now())"
                ),
                {"id": str(org_id), "name": "Nordic Test Co", "slug": slug},
            )
            await session.commit()
            tenant = (await seed_tenant(slug, session=session, empty=True)).tenant
            try:
                assert (tenant.name, tenant.auth_org_id) == ("Nordic Test Co", str(org_id))
                async with with_tenant(session, tenant.id):
                    suppliers = await session.scalars(
                        select(Supplier).where(Supplier.tenant_id == tenant.id)
                    )
                    assert suppliers.all() == []
                assert (await seed_tenant(slug, session=session, empty=True)).changed is False
            finally:
                await session.execute(delete(Tenant).where(Tenant.id == tenant.id))
                await session.execute(
                    text("DELETE FROM auth.organization WHERE id = :id"), {"id": str(org_id)}
                )
                await session.commit()
    finally:
        await migrate_engine.dispose()


async def test_seeded_negotiations_can_reach_closed(
    seeded_session: tuple[AsyncSession, Tenant],
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Every open seeded negotiation walks the real endpoints to CLOSED (#643).

    The pending Bluepeak ask is approved, sent (its draft passes a fresh firewall),
    marked sent, countered at its target, reassessed (needs a reference price),
    accepted and closed won (needs a savings event in the asked stage).
    """

    _, tenant = seeded_session
    admin = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    async with with_tenant(db, tenant.id):
        negotiations = (
            await db.scalars(select(Negotiation).where(Negotiation.tenant_id == tenant.id))
        ).all()
        open_ids = [n.id for n in negotiations if n.state != NegotiationState.CLOSED.value]
        assert {n.state for n in negotiations if n.id in open_ids} == {
            NegotiationState.WAITING_APPROVAL.value
        }
        approvals = {
            negotiation_id: await db.scalar(
                select(Approval.id)
                .join(NegotiationMessage, NegotiationMessage.id == Approval.subject_id)
                .where(
                    NegotiationMessage.negotiation_id == negotiation_id,
                    Approval.status == ApprovalStatus.PENDING.value,
                )
            )
            for negotiation_id in open_ids
        }

    for negotiation_id in open_ids:
        path = f"/negotiations/{negotiation_id}"
        approved = await client.post(
            f"/approvals/{approvals[negotiation_id]}/approve", headers=admin
        )
        assert approved.status_code == 200, approved.text
        sent = await client.post(f"{path}/send", headers=admin)
        assert sent.status_code == 200, sent.text
        marked = await client.post(
            f"{path}/mark-sent", json={"external_message_id": "seed-flow"}, headers=admin
        )
        assert marked.status_code == 200, marked.text

        # The supplier counters at the target, as classify_reply would record it.
        async with with_tenant(db, tenant.id):
            negotiation = await db.get(Negotiation, negotiation_id)
            assert negotiation is not None
            counter = NegotiationMessage.new(
                tenant_id=tenant.id,
                negotiation_id=negotiation_id,
                round=negotiation.round,
                direction="in",
                status="received",
                body=f"We can do {negotiation.target_price}.",
                classification={"kind": "counter", "counter_price": str(negotiation.target_price)},
            )
            db.add(counter)
            await db.flush()
            for event in (Event.RECEIVE, Event.CLASSIFY_COUNTER):
                negotiation = await transition(db, negotiation, event, UUID(int=0), message=counter)

        reassessed = await client.post(f"{path}/reassess", headers=admin)
        assert reassessed.status_code == 200, reassessed.text
        assert reassessed.json()["action"] == "accept"
        accepted = await client.post(f"{path}/accept-counter", headers=admin)
        assert accepted.status_code == 200, accepted.text
        # Accepting waits on its own approval (#785); the admin may decide a medium one.
        accept_approval = accepted.json()["approval"]
        assert accept_approval["status"] == "pending"
        decided = await client.post(f"/approvals/{accept_approval['id']}/approve", headers=admin)
        assert decided.status_code == 200, decided.text
        closed = await client.post(f"{path}/close", json={"outcome": "won"}, headers=admin)
        assert closed.status_code == 200, closed.text
        assert closed.json()["state"] == NegotiationState.CLOSED.value
        assert closed.json()["savings_status"] == SavingsStage.AGREED.value
        # The agreed saving cites the approval that let the counter be accepted.
        assert closed.json()["approval_id"] == accept_approval["id"]


async def test_refuses_in_production(
    seeded_session: tuple[AsyncSession, Tenant],
) -> None:
    session, tenant = seeded_session
    with pytest.raises(SeedRefused, match="production"):
        await seed_tenant(tenant.slug, session=session, env="production")


COVERS = [
    "GET /policy",
]
