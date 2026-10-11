"""Extraction calls cap the model's thinking so it cannot eat the output budget (#760)."""

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from uuid import uuid4

from app.ai import extract_contract, extract_quote
from app.integrations.pdf import Page
from app.schemas.quote_extraction import InvoiceExtraction, PageText, QuoteExtraction

if TYPE_CHECKING:
    from app.ai.provider import Provider
    from app.models.document import Document


class _RecordingProvider:
    def __init__(self, value: object) -> None:
        self._value = value
        self.calls: list[dict[str, object]] = []

    async def complete_structured(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        return SimpleNamespace(value=self._value)


def _document() -> "Document":
    return cast("Document", SimpleNamespace(id=uuid4(), filename="quote.pdf"))


async def test_extract_quote_passes_a_thinking_budget() -> None:
    provider = _RecordingProvider(QuoteExtraction.model_construct(lines=[]))
    pages = [PageText(number=1, text="Item A 10.00")]
    await extract_quote.extract_quote(cast("Provider", provider), _document(), pages)
    [call] = provider.calls
    assert call["thinking_budget"] == extract_quote.THINKING_BUDGET
    assert isinstance(call["thinking_budget"], int)


async def test_extract_invoice_passes_a_thinking_budget() -> None:
    provider = _RecordingProvider(InvoiceExtraction.model_construct(lines=[]))
    pages = [PageText(number=1, text="Item A 10.00")]
    await extract_quote.extract_invoice(cast("Provider", provider), _document(), pages)
    [call] = provider.calls
    assert call["thinking_budget"] == extract_quote.THINKING_BUDGET


async def test_extract_contract_passes_a_thinking_budget() -> None:
    value = extract_contract._IncomingExtraction.model_validate({"constraints": []})
    provider = _RecordingProvider(value)
    await extract_contract.extract(
        cast("Provider", provider), [Page(number=1, text="Net 45.", words=[])]
    )
    [call] = provider.calls
    assert call["thinking_budget"] == extract_contract.THINKING_BUDGET
    assert isinstance(call["thinking_budget"], int)


__all__: list[str] = []
