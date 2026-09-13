"""Database constraints and tenant protection for negotiation schemas."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.db.tenant import with_tenant
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.price_observation import PriceObservation, SourceType
from app.models.savings import SavingsEvent
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


async def _references(db: AsyncSession, label: str) -> dict[str, UUID]:
    """Create the referenced rows needed by direct constraint assertions."""

    tenant = Tenant.new(
        f"Negotiation {label}",
        f"org-negotiation-{label}",
        slug=f"negotiation-{label}",
    )
    user = AppUser(
        id=uuid4(),
        auth_user_id=f"negotiation-user-{label}",
        email=f"{label}@example.test",
        name="Negotiation Test User",
    )
    db.add_all([tenant, user])
    await db.flush()
    await db.commit()

    supplier = Supplier.new(
        tenant_id=tenant.id,
        name=f"Supplier {label}",
        normalized_name=f"supplier-{label}",
    )
    item = CanonicalItem.new(
        tenant_id=tenant.id,
        name=f"Canonical Item {label}",
        base_unit="each",
    )
    async with with_tenant(db, tenant.id):
        db.add_all([supplier, item])
        await db.flush()
        observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            source_type=SourceType.QUOTE,
            source_id=uuid4(),
            observed_at=datetime.now(UTC),
            quoted_price=Decimal("10"),
            quoted_unit="each",
            currency="USD",
        )
        db.add(observation)
        await db.flush()

    return {
        "tenant_id": tenant.id,
        "user_id": user.id,
        "supplier_id": supplier.id,
        "item_id": item.id,
        "observation_id": observation.id,
    }


async def _negotiation(db: AsyncSession, refs: dict[str, UUID]) -> Negotiation:
    negotiation = Negotiation.new(
        tenant_id=refs["tenant_id"],
        supplier_id=refs["supplier_id"],
        canonical_item_id=refs["item_id"],
        owner_user_id=refs["user_id"],
        currency="USD",
    )
    async with with_tenant(db, refs["tenant_id"]):
        db.add(negotiation)
        await db.flush()
    return negotiation


async def _assert_integrity_error(db: AsyncSession, value: object, tenant_id: UUID) -> None:
    """Flush one invalid row inside a savepoint and verify PostgreSQL rejects it."""

    with pytest.raises(IntegrityError):
        async with with_tenant(db, tenant_id):
            async with db.begin_nested():
                db.add(value)
                await db.flush()


@pytest.mark.asyncio
async def test_state_check_rejects_unknown_state(db: AsyncSession) -> None:
    refs = await _references(db, "state")
    invalid = Negotiation(
        id=uuid4(),
        tenant_id=refs["tenant_id"],
        supplier_id=refs["supplier_id"],
        canonical_item_id=refs["item_id"],
        state="unknown",
        round=1,
        currency="USD",
        owner_user_id=refs["user_id"],
    )
    await _assert_integrity_error(db, invalid, refs["tenant_id"])


@pytest.mark.asyncio
async def test_message_direction_and_status_checks(db: AsyncSession) -> None:
    refs = await _references(db, "message")
    negotiation = await _negotiation(db, refs)
    negotiation_id = negotiation.id

    invalid_direction = NegotiationMessage(
        id=uuid4(),
        tenant_id=refs["tenant_id"],
        negotiation_id=negotiation_id,
        round=1,
        direction="sideways",
        status="draft",
        body="test",
    )
    await _assert_integrity_error(db, invalid_direction, refs["tenant_id"])

    invalid_status = NegotiationMessage(
        id=uuid4(),
        tenant_id=refs["tenant_id"],
        negotiation_id=negotiation_id,
        round=1,
        direction="out",
        status="unknown",
        body="test",
    )
    await _assert_integrity_error(db, invalid_status, refs["tenant_id"])


@pytest.mark.asyncio
async def test_savings_realized_requires_agreed_constraint(db: AsyncSession) -> None:
    refs = await _references(db, "realized")
    invalid = SavingsEvent(
        id=uuid4(),
        tenant_id=refs["tenant_id"],
        canonical_item_id=refs["item_id"],
        supplier_id=refs["supplier_id"],
        baseline_price=Decimal("10"),
        baseline_source="price_observation",
        baseline_observation_id=refs["observation_id"],
        baseline_date=datetime.now(UTC).date(),
        realized_price=Decimal("8"),
        quantity=Decimal("100"),
        currency="USD",
        status="identified",
    )
    await _assert_integrity_error(db, invalid, refs["tenant_id"])


@pytest.mark.asyncio
async def test_savings_negative_amounts_rejected(db: AsyncSession) -> None:
    refs = await _references(db, "negative")
    invalid = SavingsEvent(
        id=uuid4(),
        tenant_id=refs["tenant_id"],
        canonical_item_id=refs["item_id"],
        supplier_id=refs["supplier_id"],
        baseline_price=Decimal("10"),
        baseline_source="price_observation",
        baseline_observation_id=refs["observation_id"],
        baseline_date=datetime.now(UTC).date(),
        quantity=Decimal("100"),
        currency="USD",
        identified_savings=Decimal("-1"),
        status="identified",
    )
    await _assert_integrity_error(db, invalid, refs["tenant_id"])


@pytest.mark.asyncio
async def test_no_total_savings_column(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        tables = await connection.run_sync(
            lambda sync_connection: [
                column["name"]
                for table in ("negotiation", "negotiation_message", "approval", "savings_event")
                for column in inspect(sync_connection).get_columns(table)
            ]
        )
    assert "total_savings" not in tables


@pytest.mark.asyncio
async def test_rls_on_all_four_tables(db: AsyncSession) -> None:
    rows = (
        await db.execute(
            text(
                """
                SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
                       p.policyname
                FROM pg_class AS c
                LEFT JOIN pg_policies AS p ON p.tablename = c.relname
                WHERE c.relname IN (
                    'negotiation', 'negotiation_message', 'approval', 'savings_event'
                )
                """
            )
        )
    ).all()
    protected = {row.relname: row for row in rows}
    assert set(protected) == {
        "negotiation",
        "negotiation_message",
        "approval",
        "savings_event",
    }
    for row in protected.values():
        assert row.relrowsecurity is True
        assert row.relforcerowsecurity is True
        assert row.policyname == f"{row.relname}_tenant_isolation"


__all__ = []
