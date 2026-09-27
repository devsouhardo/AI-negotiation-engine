"""Guarded transitions, audit rows, and concurrency safety for the negotiation FSM."""

import ast
import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from app.db.tenant import with_tenant
from app.errors import AppError
from app.models.approval import Approval, ApprovalStatus
from app.models.audit import AuditLog
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState, RiskTier
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.services.negotiation_fsm import Event, transition
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

if TYPE_CHECKING:
    from app.services.negotiation_guards import Guards


class _AllowAllGuards:
    """A guards double that always passes, for tests that are not about guards."""

    async def firewall_ok(self, message: object) -> bool:
        del message
        return True

    async def approval_decided(self, message: object) -> bool:
        del message
        return True

    async def send_recorded(self, message: object) -> bool:
        del message
        return True


async def _tenant_and_user(db: AsyncSession, label: str) -> tuple[Tenant, AppUser]:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(name=f"FSM {label} {suffix}", auth_org_id=f"fsm-{label}-{suffix}")
    user = AppUser(
        auth_user_id=f"fsm-user-{label}-{suffix}", email=f"{label}-{suffix}@example.test"
    )
    db.add_all([tenant, user])
    await db.flush()
    await db.commit()
    return tenant, user


async def _negotiation(
    db: AsyncSession,
    tenant: Tenant,
    user: AppUser,
    *,
    state: NegotiationState = NegotiationState.INITIATED,
    round: int = 1,
) -> Negotiation:
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(tenant_id=tenant.id, name="Supplier", normalized_name="supplier")
        item = CanonicalItem.new(tenant_id=tenant.id, name="Widget", base_unit="each")
        db.add_all([supplier, item])
        await db.flush()
        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,
            currency="USD",
            state=state,
            round=round,
        )
        db.add(negotiation)
        await db.flush()
    return negotiation


async def _message(
    db: AsyncSession,
    negotiation: Negotiation,
    *,
    firewall_result: dict[str, object] | None = None,
    status: str = "draft",
    sent_at: datetime | None = None,
) -> NegotiationMessage:
    async with with_tenant(db, negotiation.tenant_id):
        message = NegotiationMessage.new(
            tenant_id=negotiation.tenant_id,
            negotiation_id=negotiation.id,
            round=negotiation.round,
            direction="out",
            status=status,
            body="Draft ask",
            firewall_result=firewall_result,
            sent_at=sent_at,
        )
        db.add(message)
        await db.flush()
    return message


async def test_happy_path_initiated_to_closed_won(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "happy")
    negotiation = await _negotiation(db, tenant, user)
    guards: Guards = _AllowAllGuards()

    async with with_tenant(db, tenant.id):
        await transition(db, negotiation, Event.SET_TARGET, user.id)
        await transition(db, negotiation, Event.DRAFT, user.id)
        stub_message = {"stub": True}
        await transition(
            db, negotiation, Event.SUBMIT, user.id, guards=guards, message=stub_message
        )
        await transition(db, negotiation, Event.APPROVE, user.id)
        await transition(db, negotiation, Event.SEND, user.id, guards=guards, message=stub_message)
        await transition(db, negotiation, Event.RECEIVE, user.id)
        await transition(db, negotiation, Event.CLASSIFY_ACCEPT, user.id)
        result = await transition(db, negotiation, Event.CLOSE_WON, user.id)

    assert result.state == NegotiationState.CLOSED.value
    assert result.closed_outcome == "won"
    assert result.closed_at is not None


async def test_counter_reassess_increments_round(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "reassess")
    negotiation = await _negotiation(db, tenant, user, state=NegotiationState.COUNTER, round=2)

    async with with_tenant(db, tenant.id):
        result = await transition(db, negotiation, Event.REASSESS, user.id)

    assert result.state == NegotiationState.TARGET_SET.value
    assert result.round == 3


async def test_illegal_transition_409(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "illegal")
    negotiation = await _negotiation(db, tenant, user, state=NegotiationState.INITIATED)

    async with with_tenant(db, tenant.id):
        with pytest.raises(AppError) as excinfo:
            await transition(db, negotiation, Event.DRAFT, user.id)

    assert excinfo.value.status == 409
    assert excinfo.value.type == "illegal_transition"
    assert excinfo.value.detail == "INITIATED + draft"


async def test_submit_requires_firewall_ok(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "firewall")
    negotiation = await _negotiation(db, tenant, user, state=NegotiationState.ASK_DRAFTED)
    blocked_message = await _message(db, negotiation, firewall_result={"ok": False})

    async with with_tenant(db, tenant.id):
        with pytest.raises(AppError) as excinfo:
            await transition(db, negotiation, Event.SUBMIT, user.id, message=blocked_message)
    assert excinfo.value.type == "illegal_transition"

    cleared_message = await _message(db, negotiation, firewall_result={"ok": True})
    async with with_tenant(db, tenant.id):
        result = await transition(db, negotiation, Event.SUBMIT, user.id, message=cleared_message)

    assert result.state == NegotiationState.WAITING_APPROVAL.value


async def test_send_requires_approval_and_send_record(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "send")
    negotiation = await _negotiation(db, tenant, user, state=NegotiationState.WAITING_APPROVAL)
    message = await _message(db, negotiation, status="approved")

    async with with_tenant(db, tenant.id):
        with pytest.raises(AppError) as excinfo:
            await transition(db, negotiation, Event.SEND, user.id, message=message)
    assert excinfo.value.type == "illegal_transition"

    async with with_tenant(db, tenant.id):
        approval = Approval.new(
            tenant_id=tenant.id,
            subject_type="negotiation_message",
            subject_id=message.id,
            risk_tier=RiskTier.LOW,
            requested_by=user.id,
            reason="test",
            status=ApprovalStatus.APPROVED,
        )
        db.add(approval)
        message.status = "sent"
        message.sent_at = datetime.now(UTC)
        await db.flush()

    # approval_decided and send_recorded both pass now.
    async with with_tenant(db, tenant.id):
        result = await transition(db, negotiation, Event.SEND, user.id, message=message)

    assert result.state == NegotiationState.SENT.value


async def test_audit_row_per_transition(db: AsyncSession) -> None:
    tenant, user = await _tenant_and_user(db, "audit")
    negotiation = await _negotiation(db, tenant, user, state=NegotiationState.INITIATED)

    async with with_tenant(db, tenant.id):
        await transition(db, negotiation, Event.SET_TARGET, user.id)
        rows = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.entity_type == "negotiation",
                    AuditLog.entity_id == negotiation.id,
                    AuditLog.action == "negotiation.transition",
                )
            )
        ).all()

    assert len(rows) == 1
    row = rows[0]
    assert row.actor_id == user.id
    assert row.before is not None
    assert row.after is not None
    assert row.before["state"] == NegotiationState.INITIATED.value
    assert row.after["state"] == NegotiationState.TARGET_SET.value
    assert row.after["event"] == "set_target"


async def test_concurrent_transitions_serialised(engine: AsyncEngine) -> None:
    async with AsyncSession(bind=engine, expire_on_commit=False) as setup:
        tenant, user = await _tenant_and_user(setup, "concurrent")
        negotiation = await _negotiation(
            setup, tenant, user, state=NegotiationState.COUNTER, round=1
        )
    tenant_id, negotiation_id, user_id = tenant.id, negotiation.id, user.id

    async def _reassess() -> Negotiation:
        async with (
            AsyncSession(bind=engine, expire_on_commit=False) as session,
            with_tenant(session, tenant_id),
        ):
            negotiation_row = await session.get(Negotiation, negotiation_id)
            assert negotiation_row is not None
            return await transition(session, negotiation_row, Event.REASSESS, user_id)

    results = await asyncio.gather(_reassess(), _reassess(), return_exceptions=True)

    successes = [r for r in results if isinstance(r, Negotiation)]
    failures = [r for r in results if isinstance(r, AppError)]
    assert len(successes) == 1
    assert len(failures) == 1
    assert failures[0].type == "illegal_transition"

    async with AsyncSession(bind=engine, expire_on_commit=False) as check:
        async with with_tenant(check, tenant_id):
            final = await check.get(Negotiation, negotiation_id)
        assert final is not None
        assert final.round == 2
        assert final.state == NegotiationState.TARGET_SET.value


async def test_no_direct_state_assignment_outside_fsm() -> None:
    """Only negotiation_fsm.py may assign ``.state`` on a Negotiation instance."""

    app_root = Path(__file__).parents[2] / "app"
    allowed = app_root / "services" / "negotiation_fsm.py"
    offenders: list[str] = []

    for path in app_root.rglob("*.py"):
        if path == allowed:
            continue
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if (
                    isinstance(target, ast.Attribute)
                    and target.attr == "state"
                    and isinstance(target.value, ast.Name)
                    and target.value.id in {"negotiation", "neg", "locked"}
                ):
                    offenders.append(f"{path}:{node.lineno}")

    assert offenders == []


COVERS: list[str] = []
