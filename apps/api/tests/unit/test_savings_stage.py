"""Pure stage-transition rules: order enforced, skips illegal, never backward."""

import pytest
from app.rules.savings_stage import Event, Illegal, Stage, next_status


@pytest.mark.gate
def test_order_enforced_and_skips_illegal() -> None:
    """Identified -> asked -> agreed -> realized is the only legal order."""

    assert next_status(Stage.IDENTIFIED, Event.ASK) == Stage.ASKED
    assert next_status(Stage.ASKED, Event.AGREE) == Stage.AGREED
    assert next_status(Stage.AGREED, Event.REALIZE) == Stage.REALIZED

    # Skipping a stage is illegal, in every direction.
    assert isinstance(next_status(Stage.IDENTIFIED, Event.AGREE), Illegal)
    assert isinstance(next_status(Stage.IDENTIFIED, Event.REALIZE), Illegal)
    assert isinstance(next_status(Stage.ASKED, Event.REALIZE), Illegal)

    # Never backward.
    assert isinstance(next_status(Stage.ASKED, Event.ASK), Illegal)
    assert isinstance(next_status(Stage.AGREED, Event.ASK), Illegal)
    assert isinstance(next_status(Stage.REALIZED, Event.AGREE), Illegal)

    # Cancelled is terminal, no exits.
    assert isinstance(next_status(Stage.CANCELLED, Event.ASK), Illegal)
    assert isinstance(next_status(Stage.CANCELLED, Event.CANCEL), Illegal)


def test_cancel_allowed_before_realized_only() -> None:
    """Cancellation works from every non-realized, non-cancelled stage."""

    assert next_status(Stage.IDENTIFIED, Event.CANCEL) == Stage.CANCELLED
    assert next_status(Stage.ASKED, Event.CANCEL) == Stage.CANCELLED
    assert next_status(Stage.AGREED, Event.CANCEL) == Stage.CANCELLED

    assert isinstance(next_status(Stage.REALIZED, Event.CANCEL), Illegal)
