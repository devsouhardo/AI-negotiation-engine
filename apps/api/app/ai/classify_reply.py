"""Classify one supplier reply to a negotiation ask.

Only this module and the ``classify_reply`` prompt see the reply's raw text;
it is always the untrusted block, and our own last message is always the
trusted one, so the model can tell what the supplier actually wrote from what
it is merely quoting back (golden rule 4).
"""

from uuid import UUID

from app.ai.prompts import load as load_prompt
from app.ai.prompts.schemas import ReplyClassification
from app.ai.provider import Block, Provider, Result, Tier, TrustedText, UntrustedText


async def classify_reply(  # noqa: PLR0913 -- gateway call site is fully explicit
    provider: Provider,
    *,
    last_sent_body: str,
    reply_body: str,
    subject_id: UUID,
    tier: Tier = "pro",
    case: str | None = None,
) -> Result[ReplyClassification]:
    """Classify a supplier's reply against our own last message to them."""

    prompt = load_prompt("classify_reply")
    blocks: list[Block] = [
        TrustedText(text=f"Our last message to the supplier:\n\n{last_sent_body}"),
        UntrustedText(text=reply_body),
    ]
    return await provider.complete_structured(
        prompt=prompt,
        schema=ReplyClassification,
        user_blocks=blocks,
        subject=("negotiation", subject_id),
        tier=tier,
        case=case,
    )


__all__ = ["classify_reply"]
