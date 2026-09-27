"""Contract clause spans are derived in code from clause_text, never trusted from the model."""

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from app.ai.extract_contract import ContractExtraction, _find_span, _IncomingExtraction, extract
from app.integrations.pdf import Page

if TYPE_CHECKING:
    from app.ai.provider import Provider


def test_exact_match_span() -> None:
    page_text = "Payment is due Net 45 days after invoice."
    start, end = _find_span(page_text, page_text)
    assert (start, end) == (0, len(page_text))


def test_whitespace_drift_span() -> None:
    clause = (
        "The contract renews automatically for a 24 month term "
        "unless 30 days written notice is given."
    )
    page_text = clause.replace(" for a 24", "\nfor a  24").replace("unless 30", "unless\n30")
    start, end = _find_span(clause, page_text)
    assert page_text[start:end].split() == clause.split()


def test_span_not_found_is_rejected() -> None:
    with pytest.raises(ValueError, match="does not match"):
        _find_span("This text is nowhere on the page.", "Completely unrelated page text.")


class _FakeProvider:
    def __init__(self, constraints: list[dict[str, object]]) -> None:
        self._constraints = constraints

    async def complete_structured(self, **kwargs: object) -> object:
        del kwargs
        value = _IncomingExtraction.model_validate({"constraints": self._constraints})
        return SimpleNamespace(value=value)


async def test_auto_renewal_span_no_longer_extends_past_page_text() -> None:
    """Before #526, the model self-reported char_end, which could exceed the page."""

    text = (
        "The contract renews automatically for a 24 month term "
        "unless 30 days written notice is given."
    )
    provider = _FakeProvider(
        [
            {
                "kind": "renewal",
                "value": {"auto": True, "term_months": 24, "notice_days": 30},
                "clause_text": text,
                "page": 1,
                "confidence": "0.95",
            }
        ]
    )
    result = await extract(cast("Provider", provider), [Page(number=1, text=text, words=[])])
    assert isinstance(result, ContractExtraction)
    [constraint] = result.constraints
    assert constraint.char_end == len(text)


__all__: list[str] = []
