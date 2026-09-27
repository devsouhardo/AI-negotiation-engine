"""Rephrase a buyer's RFQ note, never adding a number the buyer did not write.

Only this module calls the model for RFQ wording (#232). The numeric block of
the RFQ email is rendered by ``app/templates/rfq_email.txt`` straight from the
RFQ's own Decimal/date rows (golden rule 2); this module's only input is the
buyer's free-text ``notes``, so a quantity, price, date or supplier name can
never reach the prompt through it. ``app/rules/rfq_wording_checks.py`` is the
deterministic gate that catches a model that invents a number anyway.
"""

from uuid import UUID

from app.ai.prompts import load as load_prompt
from app.ai.prompts.schemas import RfqWording
from app.ai.provider import Provider, Result, Tier, TrustedText

__all__ = ["draft_wording"]


async def draft_wording(
    provider: Provider,
    notes: str,
    *,
    subject_id: UUID,
    tier: Tier = "pro",
    case: str | None = None,
) -> Result[RfqWording]:
    """Rephrase ``notes`` into one polite paragraph, citing no number of its own."""

    prompt = load_prompt("rfq_wording")
    return await provider.complete_structured(
        prompt=prompt,
        schema=RfqWording,
        user_blocks=[TrustedText(text=notes)],
        subject=("negotiation_message", subject_id),
        tier=tier,
        case=case,
    )
