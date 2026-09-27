"""Deterministic check that model-polished RFQ wording invents no number.

The model called from ``app/ai/rfq_wording.py`` only ever sees the buyer's
free-text notes (#232); it never sees a quantity, date, price or currency, so
any digit sequence in its output must already be present in the buyer's own
notes or in the deterministic, Jinja-rendered numeric block. This is the
cheap, database-free gate golden rule 6 requires before a draft is stored.
"""

import re

__all__ = ["numbers_not_in_source"]

_NUMBER_TOKEN = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers_not_in_source(text: str, source: str) -> list[str]:
    """Digit sequences in ``text`` that do not appear verbatim in ``source``."""

    return [match.group() for match in _NUMBER_TOKEN.finditer(text) if match.group() not in source]
