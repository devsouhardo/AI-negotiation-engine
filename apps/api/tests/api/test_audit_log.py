"""Prove audit rows are tenant-scoped, immutable, and safe to snapshot."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.auth.principal import Principal, Role
from app.config import Settings
from app.db.base import Base
from app.db.tenant import with_tenant
from app.logging import bind_request_id, bind_user, clear_context
from app.models.audit import AuditLog
from app.models.tenant import AppUser, Tenant
from app.services.audit import audit, snapshot
from sqlalchemy import DateTime, Numeric, Table, Uuid, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.pool import NullPool

from tests.rls.probe import create_probe_role, drop_probe_role, probe_url


@pytest.fixture(scope="module")
def audit_database_url(settings: object) -> str:
    database_url = getattr(settings, "DATABASE_URL_TEST", None)
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for audit-log tests")
    return str(database_url)


@pytest.fixture(scope="module", autouse=True)
def audit_probe_role(settings: Settings, audit_database_url: str) -> Iterator[None]:
    admin_url = str(settings.DATABASE_URL_TEST_MIGRATE or audit_database_url)
    asyncio.run(create_probe_role(admin_url))
    try:
        yield
    finally:
        asyncio.run(drop_probe_role(admin_url))


@pytest_asyncio.fixture
async def probe_engine(audit_database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(probe_url(audit_database_url), poolclass=NullPool)
    try:
        yield engine
    finally:
        await engine.dispose()


async def _tenant_and_user(session: AsyncSession, label: str) -> tuple[Tenant, AppUser]:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(name=f"Audit {label} {suffix}", auth_org_id=f"audit-{label}-{suffix}")
    user = AppUser(
        auth_user_id=f"audit-user-{label}-{suffix}",
        email=f"audit-{label}-{suffix}@example.test",
    )
    session.add_all([tenant, user])
    await session.commit()
    return tenant, user


@pytest.mark.gate
async def test_helper_writes_row_with_request_id_and_actor(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "actor")
    principal = Principal(tenant_id=tenant.id, user_id=user.id, role=Role.ADMIN, is_operator=False)
    bind_request_id("audit-request-1")
    bind_user(str(user.id))

    try:
        async with with_tenant(db, tenant.id):
            row = await audit(
                db,
                action="tenant.updated",
                entity_type="tenant",
                entity_id=tenant.id,
                before={"name": "before"},
                after={"name": "after"},
                actor=principal,
            )
            await db.flush()

        assert row.tenant_id == tenant.id
        assert row.actor_type == "user"
        assert row.actor_id == user.id
        assert row.request_id == "audit-request-1"
        assert row.action == "tenant.updated"
        assert row.entity_type == "tenant"
    finally:
        clear_context()


@pytest.mark.gate
async def test_update_raises_and_delete_raises(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "immutable")
    tenant_id = tenant.id
    bind_user(str(user.id))
    bind_request_id("audit-immutable")
    try:
        async with with_tenant(db, tenant.id):
            row = await audit(
                db,
                action="test.created",
                entity_type="test",
                entity_id=None,
            )
            await db.flush()
            row_id = row.id

        # Immutability is enforced twice: 0191 revokes UPDATE/DELETE on
        # audit_log from the real runtime role apron_app outright (caught
        # here as "permission denied" before the statement ever reaches the
        # trigger), and the audit_log_immutable trigger raises "append-only"
        # for any role that somehow still held the grant.
        with pytest.raises(DBAPIError, match=r"append-only|permission denied"):
            async with with_tenant(db, tenant_id):
                await db.execute(
                    text("UPDATE audit_log SET action = 'tampered' WHERE id = :id"),
                    {"id": row_id},
                )
        await db.rollback()

        with pytest.raises(DBAPIError, match=r"append-only|permission denied"):
            async with with_tenant(db, tenant_id):
                await db.execute(
                    text("DELETE FROM audit_log WHERE id = :id"),
                    {"id": row_id},
                )
        await db.rollback()
    finally:
        clear_context()


async def test_row_rolls_back_with_failed_transaction(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "rollback")
    tenant_id = tenant.id
    bind_user(str(user.id))
    bind_request_id("audit-rollback")
    try:
        with pytest.raises(RuntimeError, match="forced failure"):
            async with with_tenant(db, tenant.id):
                await audit(
                    db,
                    action="failed.write",
                    entity_type="test",
                    entity_id=None,
                )
                raise RuntimeError("forced failure")

        async with with_tenant(db, tenant_id):
            rows = (await db.scalars(select(AuditLog))).all()
        assert rows == []
    finally:
        clear_context()


@pytest.mark.gate
async def test_rls_hides_other_tenant_rows(engine: AsyncEngine, probe_engine: AsyncEngine) -> None:
    async with AsyncSession(bind=engine, expire_on_commit=False) as owner:
        tenant_a, user = await _tenant_and_user(owner, "rls-a")
        tenant_b, _ = await _tenant_and_user(owner, "rls-b")
        async with with_tenant(owner, tenant_a.id):
            await audit(owner, action="tenant-a", entity_type="test", entity_id=None)
        async with with_tenant(owner, tenant_b.id):
            await audit(owner, action="tenant-b", entity_type="test", entity_id=None)

    bind_user(str(user.id))
    try:
        async with (
            AsyncSession(bind=probe_engine, expire_on_commit=False) as probe,
            with_tenant(probe, tenant_a.id),
        ):
            rows = (await probe.scalars(select(AuditLog.action))).all()
        assert list(rows) == ["tenant-a"]
    finally:
        clear_context()


def test_snapshot_serialises_decimal_uuid_datetime() -> None:
    class SnapshotProbe(Base):
        """A mapped row containing each scalar type snapshot supports."""

        __tablename__ = "audit_snapshot_probe"

        id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
        amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
        reference: Mapped[UUID] = mapped_column(Uuid, nullable=False)
        happened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    identifier = UUID("11111111-1111-1111-1111-111111111111")
    happened_at = datetime(2026, 9, 10, 12, 34, 56, 789000, tzinfo=UTC)
    row = SnapshotProbe(
        id=identifier,
        amount=Decimal("12.340000"),
        reference=UUID("22222222-2222-2222-2222-222222222222"),
        happened_at=happened_at,
    )

    try:
        assert snapshot(row) == {
            "id": str(identifier),
            "amount": "12.340000",
            "reference": "22222222-2222-2222-2222-222222222222",
            "happened_at": happened_at.isoformat(),
        }
    finally:
        Base.metadata.remove(cast("Table", SnapshotProbe.__table__))


def test_snapshot_rejects_secret_like_keys() -> None:
    with pytest.raises(ValueError, match="secret-like"):
        snapshot({"supplier_id": "safe", "access_token": "must-not-log"})


COVERS: list[str] = []
