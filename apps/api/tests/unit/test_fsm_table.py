"""Static shape checks on the negotiation transition table."""

from app.models.negotiation import NegotiationState
from app.services.negotiation_fsm import TRANSITIONS


def test_every_plan_state_present() -> None:
    """Plan section 7's ten states all appear somewhere in the table."""

    seen = {state for state, _event in TRANSITIONS} | set(TRANSITIONS.values())
    assert seen == set(NegotiationState)


def test_every_state_has_an_exit_except_closed() -> None:
    """Every state but CLOSED can leave; CLOSED is terminal."""

    states_with_exit = {state for state, _event in TRANSITIONS}
    for state in NegotiationState:
        if state is NegotiationState.CLOSED:
            assert state not in states_with_exit
        else:
            assert state in states_with_exit
