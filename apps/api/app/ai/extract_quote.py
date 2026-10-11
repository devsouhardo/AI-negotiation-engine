"""Propose quote and invoice lines from page text; the rules decide what is real.

The model sees each page as untrusted data behind a trusted page label and
returns strings with spans (``app.schemas.quote_extraction``). Nothing here
is persisted: ``app.rules.quote_checks`` verifies the proposal and
``app.services.quote_ingest`` writes rows only for what survived.
"""

import json

from pydantic import BaseModel

from app.ai.prompts import load as load_prompt
from app.ai.provider import Block, Provider, TrustedText, UntrustedText
from app.models.document import Document
from app.schemas.quote_extraction import InvoiceExtraction, PageText, QuoteExtraction

MAX_OUTPUT_TOKENS = 16384
# Uncapped, the pro tier spent ~15.7k of the 16,384 output tokens thinking and
# truncated the answer (#760); 2048 leaves the JSON room to finish.
THINKING_BUDGET = 2048


def page_blocks(document: Document, pages: list[PageText]) -> list[Block]:
    """Trusted metadata, then a trusted page label before each untrusted page."""

    metadata = json.dumps({"filename": document.filename}, ensure_ascii=True, sort_keys=True)
    blocks: list[Block] = [
        TrustedText(text=f"Trusted document metadata (context only):\n{metadata}")
    ]
    for page in pages:
        blocks.append(TrustedText(text=f"Page {page.number} of {len(pages)}:"))
        blocks.append(UntrustedText(text=page.text))
    return blocks


async def _extract[T: BaseModel](
    provider: Provider,
    document: Document,
    pages: list[PageText],
    *,
    schema: type[T],
    case: str | None,
) -> T:
    prompt_name = "extract_quote" if schema is QuoteExtraction else "extract_invoice"
    result = await provider.complete_structured(
        prompt=load_prompt(prompt_name),
        schema=schema,
        user_blocks=page_blocks(document, pages),
        subject=("document", document.id),
        max_output_tokens=MAX_OUTPUT_TOKENS,
        thinking_budget=THINKING_BUDGET,
        case=case,
    )
    return result.value


async def extract_quote(
    provider: Provider, document: Document, pages: list[PageText], *, case: str | None = None
) -> QuoteExtraction:
    """Propose the quote's header and lines; unverified until post-checked."""

    return await _extract(provider, document, pages, schema=QuoteExtraction, case=case)


async def extract_invoice(
    provider: Provider, document: Document, pages: list[PageText], *, case: str | None = None
) -> InvoiceExtraction:
    """Propose the invoice's identity fields and lines; unverified until post-checked."""

    return await _extract(provider, document, pages, schema=InvoiceExtraction, case=case)


__all__ = [
    "MAX_OUTPUT_TOKENS",
    "THINKING_BUDGET",
    "extract_invoice",
    "extract_quote",
    "page_blocks",
]
