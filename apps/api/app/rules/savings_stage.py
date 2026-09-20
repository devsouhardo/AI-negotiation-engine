"""Pure savings-event stage transition rules.

Four stages are never collapsed: identified, asked, agreed, realized. Order
is enforced by table construction alone -- only forward, adjacent moves (plus
two explicit self-loops for repeat writes) appear in ``TRANSITIONS``, so
skipping a stage or moving one backward is never a lookup hit and always
comes back ``Illegal``. Cancellation is legal from any stage except realized.

``Stage`` mirrors ``app.models.savings.SavingsStage``'s values exactly, but
this module stays pure (CLAUDE.md golden rule 2 / boundaries lint): it never
imports a model. The calling service converts a persisted ``status`` string
to ``Stage`` and back.
"""

from dataclasses import dataclass
from enum import StrEnum

__all__ = ["Event", "Illegal", "Stage", "next_status"]


class Stage(StrEnum):
    """The independent lifecycle stages for one savings event."""

    IDENTIFIED = "identified"
    ASKED = "asked"
    AGREED = "agreed"
    REALIZED = "realized"
    CANCELLED = "cancelled"


class Event(StrEnum):
    """Every event the savings-event stage machine accepts."""

    ASK = "ask"
    AGREE = "agree"
    REALIZE = "realize"
    CANCEL = "cancel"


@dataclass(frozen=True, slots=True)
class Illegal:
    """No legal transition exists for this (stage, event) pair."""

    current: Stage
    event: Event


_S = Stage
_E = Event

TRANSITIONS: dict[tuple[Stage, Event], Stage] = {
    (_S.IDENTIFIED, _E.ASK): _S.ASKED,
    (_S.ASKED, _E.AGREE): _S.AGREED,
    (_S.AGREED, _E.REALIZE): _S.REALIZED,
    # A later invoice or PO can prove more quantity against the same
    # savings event; realized stays realized while its amount accumulates.
    (_S.REALIZED, _E.REALIZE): _S.REALIZED,
    (_S.IDENTIFIED, _E.CANCEL): _S.CANCELLED,
    (_S.ASKED, _E.CANCEL): _S.CANCELLED,
    (_S.AGREED, _E.CANCEL): _S.CANCELLED,
}


def next_status(current: Stage, event: Event) -> Stage | Illegal:
    """The stage after ``event``, or ``Illegal`` if no such move exists.

    The only place that decides whether a savings-event stage write is
    legal; callers never move ``status`` by hand.
    """

    result = TRANSITIONS.get((current, event))
    return Illegal(current=current, event=event) if result is None else result
