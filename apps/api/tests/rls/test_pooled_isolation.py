"""Proof that with_tenant's SET LOCAL contract survives pgbouncer transaction pooling.

Read ``tests/rls/conftest.py`` first: ``pooled_engine`` has ``pool_size=1``, so
every session here is forced to reuse the single client slot pgbouncer hands
out -- exactly the scenario a leak between two tenants' transactions would
show up in -- and every isolation assertion runs as the probe role, never the
local superuser that Postgres would silently exempt from row level security.
"""

import asyncio
from uuid import UUID

import pytest
from app.db.tenant import with_tenant
from app.models.tenant import Membership, Role
from sqlalchemy import func, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.rls.conftest import SET_PROBE_ROLE, TenantPair

_ITERATIONS = 50


async def _own_membership_rows(engine: AsyncEngine, tenant_id: UUID) -> set[UUID]:
    async with (
        AsyncSession(bind=engine, expire_on_commit=False) as session,
        with_tenant(session, tenant_id) as scoped,
    ):
        await scoped.execute(SET_PROBE_ROLE)
        visible = (await scoped.scalars(select(Membership.tenant_id))).all()
    return set(visible)


async def _hold_then_release(
    engine: AsyncEngine, tenant_id: UUID, other_started: asyncio.Event
) -> set[UUID]:
    """Open the pool's one slot and hold it until the other side has started queuing for it."""

    async with (
        AsyncSession(bind=engine, expire_on_commit=False) as session,
        with_tenant(session, tenant_id) as scoped,
    ):
        await scoped.execute(SET_PROBE_ROLE)
        await other_started.wait()
        visible = (await scoped.scalars(select(Membership.tenant_id))).all()
    return set(visible)


async def _queue_after_signalling(
    engine: AsyncEngine, tenant_id: UUID, other_started: asyncio.Event
) -> set[UUID]:
    """Signal that a checkout is about to be attempted, then genuinely queue for the one slot."""

    other_started.set()
    return await _own_membership_rows(engine, tenant_id)


async def _interleaved_pair(
    engine: AsyncEngine, first_tenant: UUID, second_tenant: UUID
) -> tuple[set[UUID], set[UUID]]:
    """Force two sessions to contend for the single pgbouncer slot, in a fixed order.

    ``first_tenant``'s session opens the slot and deliberately does not let go
    of it until ``second_tenant``'s session has started trying to acquire it --
    ``pool_size=1`` then makes that second acquisition block for real, not by
    accident of scheduling, until the first session's transaction ends.
    """

    other_started = asyncio.Event()
    return await asyncio.gather(
        _hold_then_release(engine, first_tenant, other_started),
        _queue_after_signalling(engine, second_tenant, other_started),
    )


@pytest.mark.gate
async def test_interleaved_tenants_see_only_own_rows_50x(
    pooled_engine: AsyncEngine, two_tenants: TenantPair
) -> None:
    for i in range(_ITERATIONS):
        first, second = (
            (two_tenants.tenant_a, two_tenants.tenant_b)
            if i % 2 == 0
            else (two_tenants.tenant_b, two_tenants.tenant_a)
        )
        first_visible, second_visible = await _interleaved_pair(pooled_engine, first, second)
        assert first_visible == {first}, f"iteration {i}: tenant {first} saw {first_visible}"
        assert second_visible == {second}, f"iteration {i}: tenant {second} saw {second_visible}"


async def test_setting_absent_on_fresh_session_after_block(
    pooled_engine: AsyncEngine, two_tenants: TenantPair
) -> None:
    await _own_membership_rows(pooled_engine, two_tenants.tenant_a)

    # A brand new logical session on the same one-slot pool: if it lands on the
    # backend connection the block above used, app.tenant_id must not still
    # carry tenant_a's id -- NULLIF's docstring in app/migrations/rls.py is
    # why this is "" rather than NULL once a session has ever touched it.
    async with pooled_engine.connect() as connection:
        value = await connection.scalar(text("SELECT current_setting('app.tenant_id', true)"))
        await connection.rollback()

    assert value == ""


@pytest.mark.gate
async def test_no_context_sees_zero_rows_on_pooled_connection(
    pooled_engine: AsyncEngine, two_tenants: TenantPair, monkeypatch: pytest.MonkeyPatch
) -> None:
    sanity = await _own_membership_rows(pooled_engine, two_tenants.tenant_a)
    assert sanity == {two_tenants.tenant_a}  # a leak would have something to leak

    # The application guard normally refuses an unscoped tenant-table query;
    # bypassing it here isolates the database policy, one layer below, as the
    # thing actually under test on the pooled connection.
    monkeypatch.setenv("ALLOW_UNSCOPED", "1")
    async with pooled_engine.connect() as connection, connection.begin():
        await connection.execute(SET_PROBE_ROLE)
        count = await connection.scalar(select(func.count()).select_from(Membership))

    assert count == 0


@pytest.mark.xfail(
    strict=True,
    reason=(
        "documents why SET LOCAL is mandatory: pgbouncer's server_reset_query "
        "(DISCARD ALL) currently wipes a bare SET before the next session on the "
        "pool can observe it, so the assertion below fails. It must keep failing: "
        "an XPASS here means pgbouncer regressed to session pooling (or its reset "
        "was turned off) and a bare SET would leak tenant context between tenants "
        "for real."
    ),
)
async def test_plain_set_leaks_across_pool(pooled_engine: AsyncEngine) -> None:
    leaked_value = "deadbeef-dead-beef-dead-beefdeadbeef"
    async with pooled_engine.connect() as connection, connection.begin():
        # is_local=false is the non-LOCAL "SET" this test exists to warn about.
        await connection.execute(
            text("SELECT set_config('app.tenant_id', :value, false)"), {"value": leaked_value}
        )

    async with pooled_engine.connect() as connection:
        observed = await connection.scalar(text("SELECT current_setting('app.tenant_id', true)"))
        await connection.rollback()

    assert observed == leaked_value


@pytest.mark.gate
async def test_insert_with_wrong_tenant_id_rejected_by_with_check(
    pooled_engine: AsyncEngine, two_tenants: TenantPair
) -> None:
    with pytest.raises(ProgrammingError, match="row-level security"):
        async with AsyncSession(bind=pooled_engine, expire_on_commit=False) as session:
            async with with_tenant(session, two_tenants.tenant_a) as scoped:
                await scoped.execute(SET_PROBE_ROLE)
                scoped.add(
                    Membership(
                        tenant_id=two_tenants.tenant_b,
                        user_id=two_tenants.user_id,
                        role=Role.BUYER,
                    )
                )
