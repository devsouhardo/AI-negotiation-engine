"""Cross-tenant isolation proof for evidence and evidence_link, through pgbouncer.

Read ``tests/rls/conftest.py`` first: every assertion here runs through
``pooled_engine`` (``DATABASE_URL_TEST_POOLED``, ``pool_size=1``) as
``tests.rls.probe.ROLE`` (a real ``NOSUPERUSER NOBYPASSRLS`` role), the same
proof shape ``test_pooled_isolation.py`` uses for ``membership``.

``evidence.source_id`` carries no foreign key (it is polymorphic across five
source tables), so this test cites an arbitrary uuid rather than a real
source row -- only the RLS policies on ``evidence`` and ``evidence_link``
themselves are under test here. Both tables are cleaned up explicitly at the
end: ``conftest.py``'s module-scoped teardown only clears ``membership``,
``tenant`` and ``app_user`` for these fixture tenants, and evidence_link's
own ``ON DELETE RESTRICT`` back to evidence would otherwise leave the tenant
FK-blocked when that teardown runs.
"""

from uuid import UUID, uuid4

import pytest
from app.config import Settings
from app.db.tenant import with_tenant
from app.models.evidence import Evidence, EvidenceLink, EvidenceRole, EvidenceSubjectType
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.rls.conftest import SET_PROBE_ROLE, TenantPair
from tests.rls.probe import admin_connection


async def _seed_evidence_and_link(engine: AsyncEngine, tenant_id: UUID) -> None:
    async with (
        AsyncSession(bind=engine, expire_on_commit=False) as session,
        with_tenant(session, tenant_id) as scoped,
    ):
        evidence = Evidence.new(
            tenant_id=tenant_id,
            source_type="document_chunk",
            source_id=uuid4(),
            quoted_text="supporting notes",
        )
        scoped.add(evidence)
        await scoped.flush()

        link = EvidenceLink.new(
            tenant_id=tenant_id,
            subject_type=EvidenceSubjectType.SAVINGS_EVENT,
            subject_id=uuid4(),
            evidence_id=evidence.id,
            role=EvidenceRole.ASSUMPTION,
        )
        scoped.add(link)
        await scoped.flush()
        await scoped.commit()


async def _visible_evidence_and_link_tenants(
    engine: AsyncEngine, tenant_id: UUID
) -> tuple[set[UUID], set[UUID]]:
    async with (
        AsyncSession(bind=engine, expire_on_commit=False) as session,
        with_tenant(session, tenant_id) as scoped,
    ):
        await scoped.execute(SET_PROBE_ROLE)
        evidence_tenants = set((await scoped.scalars(select(Evidence.tenant_id))).all())
        link_tenants = set((await scoped.scalars(select(EvidenceLink.tenant_id))).all())
    return evidence_tenants, link_tenants


async def _delete_evidence_fixtures(database_url: str, tenant_ids: tuple[UUID, ...]) -> None:
    # A raw admin_connection never sets app.tenant_id, so this must run as a
    # role that bypasses RLS outright (superuser locally/CI) -- on
    # direct_database_url alone (apron_app) the DELETE would match zero rows
    # and silently leave these fixtures orphaned, exactly like
    # tests/rls/conftest.py's own _delete_fixtures docstring explains.
    connection = await admin_connection(database_url)
    try:
        await connection.execute(
            "DELETE FROM evidence_link WHERE tenant_id = ANY($1::uuid[])", list(tenant_ids)
        )
        await connection.execute(
            "DELETE FROM evidence WHERE tenant_id = ANY($1::uuid[])", list(tenant_ids)
        )
    finally:
        await connection.close()


@pytest.mark.gate
async def test_tenant_b_sees_no_evidence_or_links_of_tenant_a(
    pooled_engine: AsyncEngine,
    two_tenants: TenantPair,
    settings: Settings,
    direct_database_url: str,
) -> None:
    await _seed_evidence_and_link(pooled_engine, two_tenants.tenant_a)
    await _seed_evidence_and_link(pooled_engine, two_tenants.tenant_b)

    try:
        a_evidence, a_links = await _visible_evidence_and_link_tenants(
            pooled_engine, two_tenants.tenant_a
        )
        b_evidence, b_links = await _visible_evidence_and_link_tenants(
            pooled_engine, two_tenants.tenant_b
        )

        assert a_evidence == {two_tenants.tenant_a}
        assert a_links == {two_tenants.tenant_a}
        assert b_evidence == {two_tenants.tenant_b}
        assert b_links == {two_tenants.tenant_b}
    finally:
        admin_url = str(settings.DATABASE_URL_TEST_MIGRATE or direct_database_url)
        await _delete_evidence_fixtures(admin_url, (two_tenants.tenant_a, two_tenants.tenant_b))
