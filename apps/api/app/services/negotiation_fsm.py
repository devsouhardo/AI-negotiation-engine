"""The negotiation state machine: the only place `Negotiation.state` changes.

Plan section 7's ten states, driven by one transition table. `transition()`
locks the negotiation row, checks the table and any guard for the requested
event, applies the move, and writes one `audit_log` row. An event that has no
entry for the negotiation's current state, or whose guard fails, is a 409
`illegal_transition` -- including for an admin actor, since guards never look
at who is asking.

The approved-but-unsent moment is `WAITING_APPROVAL` with `approval.status =
approved` on the linked approval row, not an eleventh state: `approve` is a
self-loop that leaves `state` unchanged, and the real move to `SENT` happens
on `send`, gated by `approval_decided` and `send_recorded`.

Accepting a counter waits the same way, without a state of its own (#785): the
negotiation stays `COUNTER` while the accept's approval row (its subject is the
supplier's counter message) is pending, and `accept_counter` fires only once
that row is approved. `reclassify` takes a counter back to `SUPPLIER_RESPONSE`
so the same classify events read it again; `edit_target` reopens the target
step from a pending ask (#799).

| From              | Event            | To                | Guard(s)                    |
|-------------------|------------------|-------------------|------------------------------|
| INITIATED         | set_target       | TARGET_SET        |                              |
| INITIATED         | close_lost       | CLOSED            |                              |
| TARGET_SET        | draft            | ASK_DRAFTED       |                              |
| TARGET_SET        | close_lost       | CLOSED            |                              |
| ASK_DRAFTED       | draft            | ASK_DRAFTED       | (redraft)                    |
| ASK_DRAFTED       | submit           | WAITING_APPROVAL  | firewall_ok                  |
| ASK_DRAFTED       | close_lost       | CLOSED            |                              |
| WAITING_APPROVAL  | approve          | WAITING_APPROVAL  | (approval row records it)    |
| WAITING_APPROVAL  | send             | SENT              | approval_decided, send_recorded |
| WAITING_APPROVAL  | reject_approval  | ASK_DRAFTED       |                              |
| WAITING_APPROVAL  | edit_target      | TARGET_SET        | (pending approval withdrawn) |
| WAITING_APPROVAL  | close_lost       | CLOSED            |                              |
| SENT              | receive          | SUPPLIER_RESPONSE |                              |
| SENT              | close_lost       | CLOSED            |                              |
| SUPPLIER_RESPONSE | classify_accept  | ACCEPT            |                              |
| SUPPLIER_RESPONSE | classify_counter | COUNTER           |                              |
| SUPPLIER_RESPONSE | classify_reject  | REJECT            |                              |
| SUPPLIER_RESPONSE | close_lost       | CLOSED            |                              |
| COUNTER           | reassess         | TARGET_SET        | (round + 1)                  |
| COUNTER           | accept_counter   | ACCEPT            | approval_decided             |
| COUNTER           | reclassify       | SUPPLIER_RESPONSE | (a classify event follows)   |
| COUNTER           | close_lost       | CLOSED            |                              |
| ACCEPT            | close_won        | CLOSED            |                              |
| ACCEPT            | close_lost       | CLOSED            |                              |
| REJECT            | close_lost       | CLOSED            |                              |
| REJECT            | escalate         | WAITING_APPROVAL  | (admin decides next ask)     |
| CLOSED            |                  |                   | terminal, no exits           |
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import Conflict, NotFound
from app.models.negotiation import Negotiation, NegotiationState
from app.services.audit import Actor, JSONValue, audit, snapshot
from app.services.negotiation_guards import DefaultGuards, Guards


class Event(StrEnum):
    """Every event the negotiation FSM accepts."""

    SET_TARGET = "set_target"
    DRAFT = "draft"
    SUBMIT = "submit"
    APPROVE = "approve"
    REJECT_APPROVAL = "reject_approval"
    SEND = "send"
    RECEIVE = "receive"
    CLASSIFY_ACCEPT = "classify_accept"
    CLASSIFY_COUNTER = "classify_counter"
    CLASSIFY_REJECT = "classify_reject"
    REASSESS = "reassess"
    ACCEPT_COUNTER = "accept_counter"
    RECLASSIFY = "reclassify"
    EDIT_TARGET = "edit_target"
    CLOSE_WON = "close_won"
    CLOSE_LOST = "close_lost"
    ESCALATE = "escalate"


_S = NegotiationState
_E = Event

TRANSITIONS: dict[tuple[NegotiationState, Event], NegotiationState] = {
    (_S.INITIATED, _E.SET_TARGET): _S.TARGET_SET,
    (_S.INITIATED, _E.CLOSE_LOST): _S.CLOSED,
    (_S.TARGET_SET, _E.DRAFT): _S.ASK_DRAFTED,
    (_S.TARGET_SET, _E.CLOSE_LOST): _S.CLOSED,
    (_S.ASK_DRAFTED, _E.DRAFT): _S.ASK_DRAFTED,
    (_S.ASK_DRAFTED, _E.SUBMIT): _S.WAITING_APPROVAL,
    (_S.ASK_DRAFTED, _E.CLOSE_LOST): _S.CLOSED,
    (_S.WAITING_APPROVAL, _E.APPROVE): _S.WAITING_APPROVAL,
    (_S.WAITING_APPROVAL, _E.SEND): _S.SENT,
    (_S.WAITING_APPROVAL, _E.REJECT_APPROVAL): _S.ASK_DRAFTED,
    (_S.WAITING_APPROVAL, _E.EDIT_TARGET): _S.TARGET_SET,
    (_S.WAITING_APPROVAL, _E.CLOSE_LOST): _S.CLOSED,
    (_S.SENT, _E.RECEIVE): _S.SUPPLIER_RESPONSE,
    (_S.SENT, _E.CLOSE_LOST): _S.CLOSED,
    (_S.SUPPLIER_RESPONSE, _E.CLASSIFY_ACCEPT): _S.ACCEPT,
    (_S.SUPPLIER_RESPONSE, _E.CLASSIFY_COUNTER): _S.COUNTER,
    (_S.SUPPLIER_RESPONSE, _E.CLASSIFY_REJECT): _S.REJECT,
    (_S.SUPPLIER_RESPONSE, _E.CLOSE_LOST): _S.CLOSED,
    (_S.COUNTER, _E.REASSESS): _S.TARGET_SET,
    (_S.COUNTER, _E.ACCEPT_COUNTER): _S.ACCEPT,
    (_S.COUNTER, _E.RECLASSIFY): _S.SUPPLIER_RESPONSE,
    (_S.COUNTER, _E.CLOSE_LOST): _S.CLOSED,
    (_S.ACCEPT, _E.CLOSE_WON): _S.CLOSED,
    (_S.ACCEPT, _E.CLOSE_LOST): _S.CLOSED,
    (_S.REJECT, _E.CLOSE_LOST): _S.CLOSED,
    (_S.REJECT, _E.ESCALATE): _S.WAITING_APPROVAL,
}

# Events that need a fact named "message" and every Guards check that must pass.
_GUARDED_EVENTS: dict[Event, tuple[str, ...]] = {
    Event.SUBMIT: ("firewall_ok",),
    Event.SEND: ("approval_decided", "send_recorded"),
    # The message is the supplier's counter; its accept approval must be decided (#785).
    Event.ACCEPT_COUNTER: ("approval_decided",),
}


async def _guards_pass(guards: Guards, event: Event, facts: dict[str, object]) -> bool:
    guard_names = _GUARDED_EVENTS.get(event)
    if guard_names is None:
        return True
    message = facts.get("message")
    if message is None:
        return False
    for name in guard_names:
        check = getattr(guards, name)
        if not await check(message):
            return False
    return True


def _fact_value(value: object) -> JSONValue:
    """Serialise a fact for the audit row, snapshotting mapped rows."""

    try:
        return snapshot(value)
    except TypeError:
        return repr(value)


async def transition(
    session: AsyncSession,
    negotiation: Negotiation,
    event: Event,
    actor: Actor,
    *,
    guards: Guards | None = None,
    **facts: object,
) -> Negotiation:
    """Apply one guarded transition and audit it.

    Locks the negotiation row with ``SELECT ... FOR UPDATE`` for the life of
    the caller's transaction, so two concurrent transitions on the same
    negotiation serialise instead of racing: the second call re-reads the
    row's current state only after the first commits or rolls back.
    """

    resolved_guards = guards if guards is not None else DefaultGuards(session)

    locked = await session.scalar(
        select(Negotiation)
        .where(Negotiation.id == negotiation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise NotFound(f"Negotiation {negotiation.id} was not found")

    current_state = NegotiationState(locked.state)
    new_state = TRANSITIONS.get((current_state, event))
    if new_state is None or not await _guards_pass(resolved_guards, event, facts):
        raise Conflict(f"{current_state} + {event}", type="illegal_transition")

    before = snapshot(locked)

    locked.state = new_state.value
    if event is Event.REASSESS:
        locked.round = locked.round + 1
    if event in (Event.CLOSE_WON, Event.CLOSE_LOST):
        locked.closed_outcome = "won" if event is Event.CLOSE_WON else "lost"
        locked.closed_at = datetime.now(UTC)

    await session.flush()
    await session.refresh(locked)

    after = snapshot(locked)
    after["event"] = event.value
    after["facts"] = {key: _fact_value(value) for key, value in facts.items()}

    await audit(
        session,
        action="negotiation.transition",
        entity_type="negotiation",
        entity_id=locked.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", after),
        actor=actor,
    )

    return locked


__all__ = ["TRANSITIONS", "Event", "transition"]
