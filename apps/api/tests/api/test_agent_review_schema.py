"""Prove the agent activity and human review database schema."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from app.config import Settings
from app.db.tenant import with_tenant
from app.models.agent import AgentAction, AgentRun
from app.models.review import ReviewItem, ReviewKind
from app.models.tenant import Tenant
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.conftest import migrate_as
from tests.rls.probe import admin_connection, create_probe_role, drop_probe_role, probe_url

_PROBE_LABEL = "agent-review-schema"


@pytest.fixture(scope="module")
def database_url(settings: object) -> str:
    value = getattr(settings, "DATABASE_URL_TEST", None)
    if value is None:
        pytest.skip("DATABASE_URL_TEST is required for agent-review schema tests")
    return str(value)


@pytest.fixture(scope="module", autouse=True)
def migrated_database(settings: Settings, database_url: str) -> Iterator[None]:
    """Migrate and install the probe role with a DDL/CREATEROLE-capable connection.

    database_url (DATABASE_URL_TEST) no longer has either once it points at a
    real NOSUPERUSER NOBYPASSRLS role like apron_app; DATABASE_URL_TEST_MIGRATE
    supplies a privileged role when configured, falling back to database_url
    (today's behavior) when unset.
    """

    admin_url = str(settings.DATABASE_URL_TEST_MIGRATE or database_url)
    config = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    with migrate_as(admin_url):
        command.upgrade(config, "head")
    asyncio.run(create_probe_role(admin_url))
    try:
        yield
    finally:
        # A raw asyncpg admin_connection never sets app.tenant_id, so this
        # cross-tenant cleanup needs a role that bypasses RLS outright; on
        # database_url itself (apron_app) it would silently match zero rows.
        asyncio.run(_delete_probe_rows(admin_url))
        asyncio.run(drop_probe_role(admin_url))


async def _delete_probe_rows(database_url: str) -> None:
    connection = await admin_connection(database_url)
    try:
        await connection.execute(
            "DELETE FROM agent_run WHERE tenant_id IN "
            "(SELECT id FROM tenant WHERE auth_org_id LIKE $1)",
            f"org-{_PROBE_LABEL}-%",
        )
        await connection.execute(
            "DELETE FROM review_item WHERE tenant_id IN "
            "(SELECT id FROM tenant WHERE auth_org_id LIKE $1)",
            f"org-{_PROBE_LABEL}-%",
        )
        await connection.execute(
            "DELETE FROM tenant WHERE auth_org_id LIKE $1",
            f"org-{_PROBE_LABEL}-%",
        )
    finally:
        await connection.close()


@pytest_asyncio.fixture
async def probe_engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(probe_url(database_url), poolclass=NullPool)
    try:
        yield engine
    finally:
        await engine.dispose()


def _run(tenant_id: uuid.UUID, *, status: str = "ok") -> AgentRun:
    return AgentRun(
        tenant_id=tenant_id,
        kind="extract_quote",
        model="model-under-test",
        prompt_name="extract_quote",
        prompt_version="v1",
        input_tokens=10,
        output_tokens=20,
        cost_usd=Decimal("0.012345"),
        status=status,
        duration_ms=42,
        request_id=f"request-{uuid.uuid4()}",
    )


def _review(
    tenant_id: uuid.UUID,
    *,
    kind: ReviewKind = ReviewKind.OTHER,
    dedupe_key: str | None = None,
) -> ReviewItem:
    resolved_dedupe_key = dedupe_key if dedupe_key is not None else f"review:{uuid.uuid4()}"
    return ReviewItem(
        tenant_id=tenant_id,
        kind=kind,
        subject_type="document",
        subject_id=uuid.uuid4(),
        reason="Needs human review",
        dedupe_key=resolved_dedupe_key,
    )


async def test_run_status_and_cost_columns(db: AsyncSession) -> None:
    tenant_id = uuid.uuid4()
    run = _run(tenant_id, status="blocked")
    async with with_tenant(db, tenant_id):
        db.add(run)
        await db.flush()

    assert run.status == "blocked"
    assert run.cost_usd == Decimal("0.012345")
    assert run.input_tokens == 10
    assert run.output_tokens == 20


async def test_action_cascade_with_run(db: AsyncSession) -> None:
    tenant_id = uuid.uuid4()
    run = _run(tenant_id)
    async with with_tenant(db, tenant_id):
        db.add(run)
        await db.flush()
        action = AgentAction(
            tenant_id=tenant_id,
            run_id=run.id,
            tool="send_supplier_message",
            input={"supplier_id": str(uuid.uuid4())},
            allowed=False,
            reason="Requires approval",
        )
        db.add(action)
        await db.flush()

        await db.delete(run)
        await db.flush()

    async with with_tenant(db, tenant_id):
        assert await db.scalar(select(AgentAction.id).where(AgentAction.id == action.id)) is None


async def test_review_kind_check_constraint(db: AsyncSession) -> None:
    tenant_id = uuid.uuid4()
    rows = [_review(tenant_id, kind=kind) for kind in ReviewKind]
    async with with_tenant(db, tenant_id):
        db.add_all(rows)
        await db.flush()
    assert {row.kind for row in rows} == set(ReviewKind)

    with pytest.raises(IntegrityError):
        async with with_tenant(db, tenant_id):
            async with db.begin_nested():
                db.add(
                    ReviewItem(
                        tenant_id=tenant_id,
                        kind="not_a_review_kind",
                        subject_type="document",
                        subject_id=uuid.uuid4(),
                        reason="invalid",
                    )
                )
                await db.flush()


async def test_review_dedupe_key_unique_per_tenant(db: AsyncSession) -> None:
    tenant_a = uuid.uuid4()
    tenant_b = uuid.uuid4()
    async with with_tenant(db, tenant_a):
        db.add(_review(tenant_a, dedupe_key="document:123"))
        await db.flush()
    async with with_tenant(db, tenant_b):
        db.add(_review(tenant_b, dedupe_key="document:123"))
        await db.flush()

    with pytest.raises(IntegrityError):
        async with with_tenant(db, tenant_a):
            async with db.begin_nested():
                db.add(_review(tenant_a, dedupe_key="document:123"))
                await db.flush()


async def test_rls_on_all_three_tables(
    database_url: str, probe_engine: AsyncEngine, engine: AsyncEngine
) -> None:
    suffix = uuid.uuid4().hex[:10]
    async with AsyncSession(bind=engine, expire_on_commit=False) as owner:
        tenant_a = Tenant.new(
            name=f"Agent review A {suffix}",
            auth_org_id=f"org-{_PROBE_LABEL}-a-{suffix}",
        )
        tenant_b = Tenant.new(
            name=f"Agent review B {suffix}",
            auth_org_id=f"org-{_PROBE_LABEL}-b-{suffix}",
        )
        owner.add_all([tenant_a, tenant_b])
        await owner.commit()

        run_a = _run(tenant_a.id)
        run_b = _run(tenant_b.id)
        async with with_tenant(owner, tenant_a.id):
            owner.add(run_a)
            await owner.flush()
            owner.add(
                AgentAction(
                    tenant_id=tenant_a.id,
                    run_id=run_a.id,
                    tool="extract_quote",
                    input={},
                    allowed=True,
                )
            )
            owner.add(_review(tenant_a.id, dedupe_key=f"a:{suffix}"))
        async with with_tenant(owner, tenant_b.id):
            owner.add(run_b)
            await owner.flush()
            owner.add(
                AgentAction(
                    tenant_id=tenant_b.id,
                    run_id=run_b.id,
                    tool="extract_quote",
                    input={},
                    allowed=True,
                )
            )
            owner.add(_review(tenant_b.id, dedupe_key=f"b:{suffix}"))

    async with probe_engine.connect() as connection:
        policies = (
            await connection.execute(
                text(
                    "SELECT tablename, relrowsecurity, relforcerowsecurity "
                    "FROM pg_policies "
                    "JOIN pg_class ON pg_class.relname = pg_policies.tablename "
                    "WHERE schemaname = 'public' AND tablename IN "
                    "('agent_run', 'agent_action', 'review_item') "
                    "GROUP BY tablename, relrowsecurity, relforcerowsecurity "
                    "ORDER BY tablename"
                )
            )
        ).all()
    assert [(row[0], row[1], row[2]) for row in policies] == [
        ("agent_action", True, True),
        ("agent_run", True, True),
        ("review_item", True, True),
    ]

    async with (
        AsyncSession(bind=probe_engine, expire_on_commit=False) as probe,
        with_tenant(probe, tenant_a.id),
    ):
        runs = (await probe.scalars(select(AgentRun.tenant_id))).all()
        actions = (await probe.scalars(select(AgentAction.tenant_id))).all()
        reviews = (await probe.scalars(select(ReviewItem.tenant_id))).all()

    assert list(runs) == [tenant_a.id]
    assert list(actions) == [tenant_a.id]
    assert list(reviews) == [tenant_a.id]


COVERS: list[str] = []
