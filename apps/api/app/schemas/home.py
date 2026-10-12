"""Home's deals in motion (#774): each item and supplier pair on its journey.

The web turns ``event`` into a sentence and ``state`` into a color; every number in
that sentence is a ledger value carried here unchanged, never computed in the browser.
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.opportunity import OpportunityConfidence
from app.schemas.base import DisplayPrice

# The six journey stages, left to right; nothing sits in bring_in yet (files in
# flight are their own list), but the track always draws all six.
DealStage = Literal["bring_in", "check", "find", "negotiate", "approve", "prove"]

# Who moves it next: you (amber), APRON (sky), someone else (white), or nobody (green).
DealState = Literal[
    "waiting_on_you",
    "issue",
    "ready",
    "working",
    "waiting_on_supplier",
    "waiting_on_approver",
    "waiting_on_invoice",
    "done",
]

# What just happened, which picks the sentence.
DealEvent = Literal[
    "pack_unknown",
    "tax_unknown",
    "item_unmapped",
    "saving_found",
    "ask_to_draft",
    "drafting_ask",
    "ask_drafted",
    "decision_needed",
    "waiting_for_approver",
    "ready_to_send",
    "waiting_for_reply",
    "supplier_replied",
    "supplier_countered",
    "supplier_accepted",
    "supplier_declined",
    "waiting_for_invoice",
    "price_not_honoured",
    "realized",
]

# The one button, and so the screen it opens.
DealAction = Literal[
    "answer_question",
    "start_negotiation",
    "open_negotiation",
    "decide",
    "log_reply",
    "answer_supplier",
    "close_deal",
    "add_invoice",
    "review_issue",
    "view_savings",
]


class DealOut(BaseModel):
    """One deal: where it is, what happened, since when, and the action that moves it."""

    model_config = ConfigDict(extra="forbid")

    key: str
    stage: DealStage
    state: DealState
    event: DealEvent
    action: DealAction
    since: datetime
    item_id: UUID | None = None
    item_name: str | None = None
    supplier_id: UUID | None = None
    supplier_name: str | None = None
    round: int | None = None
    currency: str | None = None
    confidence: OpportunityConfidence | None = None
    identified_savings: Decimal | None = None
    realized_savings: Decimal | None = None
    target_price: DisplayPrice | None = None
    counter_price: DisplayPrice | None = None
    agreed_price: DisplayPrice | None = None
    invoiced_price: DisplayPrice | None = None
    invoice_count: int | None = None
    pack_name: str | None = None
    units_per_pack: Decimal | None = None
    review_item_id: UUID | None = None
    opportunity_id: UUID | None = None
    negotiation_id: UUID | None = None
    approval_id: UUID | None = None


__all__ = ["DealAction", "DealEvent", "DealOut", "DealStage", "DealState"]
