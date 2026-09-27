"""Deterministic check that model-polished RFQ wording invents no number.

The model called from ``app/ai/rfq_wording.py`` only ever sees the buyer's
free-text notes (#232); it never sees a quantity, date, price or currency, so
any number token in its output must already be a number token the buyer's
own notes contain. This is the cheap, database-free gate golden rule 6
requires before a draft is stored.

The comparison is whole-token, not substring: a text output of "5" must not
pass just because the source contains "0.52" or "500", and "20" must not pass
just because the source contains "2026". Matching a number requires the same
digits, not a smaller number's digits happening to appear inside a bigger one.
"""

import re

__all__ = ["numbers_not_in_source"]

_NUMBER_TOKEN = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers_not_in_source(text: str, source: str) -> list[str]:
    """Number tokens in ``text`` that are not themselves number tokens in ``source``."""

    source_numbers = {match.group() for match in _NUMBER_TOKEN.finditer(source)}
    return [
        match.group()
        for match in _NUMBER_TOKEN.finditer(text)
        if match.group() not in source_numbers
    ]
